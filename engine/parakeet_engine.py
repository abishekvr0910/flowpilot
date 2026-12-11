"""English dictation with NVIDIA Parakeet Unified EN through transcribe.cpp.

transcribe.cpp (MIT, ggml) runs the model on any GPU through Vulkan, or on the CPU,
and decodes only the audio it is given. The streaming API lets FlowPilot decode while
the user is still speaking, so at stop only the last moment remains to be finalized.

Measured 2026-12-11 on an RTX 3050 laptop:
- WER 7.04% on the 10-clip tuning set and 4.62% on 20 held-out FLEURS clips.
  FlowPilot's Whisper base default scored 13.6% and about 10.3% on the same clips.
- Streaming finalize took 97 ms p50, against about 300 ms for an offline decode after a pause.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

import numpy as np

logger = logging.getLogger("FlowPilot.Parakeet")

PARAKEET_MODEL_ID = "parakeet-en"
MODEL_DIR_NAME = "parakeet-unified-en-0.6b"
MODEL_FILENAME = "parakeet-unified-en-0.6b-Q8_0.gguf"
MODEL_REPO = "handy-computer/parakeet-unified-en-0.6b-gguf"
MODEL_REVISION = "843b1b175ace04f5a89d379c79e2518c0d065b25"
MODEL_SHA256 = "4b50b6dd862bf6e346929aaf4f5eaacec003bfa3f56462d6c874b41ef2f38795"
MODEL_BYTES = 731_357_568

_RUNTIME_OK: Optional[bool] = None


def model_search_dirs() -> List[Path]:
    dirs: List[Path] = []
    env_dir = os.environ.get("FLOWPILOT_MODEL_DIR")
    if env_dir:
        dirs.append(Path(env_dir))
    if hasattr(sys, "_MEIPASS"):
        dirs.append(Path(sys._MEIPASS) / "models")
    exe_dir = Path(os.path.abspath(sys.executable)).parent
    dirs += [exe_dir / "_internal" / "models", exe_dir / "models",
             Path(__file__).resolve().parent.parent / "models",
             Path(os.path.expanduser("~")) / ".flowpilot" / "models"]
    return dirs


def find_model() -> Optional[Path]:
    """Path of the Parakeet GGUF file, or None when it is not installed."""
    for base in model_search_dirs():
        for candidate in (base / MODEL_DIR_NAME / MODEL_FILENAME, base / MODEL_FILENAME):
            if candidate.is_file():
                return candidate
    return None


def gpu_available() -> bool:
    """True when transcribe.cpp can use a graphics chip (Vulkan), integrated ones included.

    Without one Parakeet still works but is slow: measured 2026-12-11 on an i5-12500H,
    text came 1.3 s after stop with 2 cores busy, against 0.6 s on its Intel UHD graphics
    and 0.2 s on an RTX 3050.
    """
    if not runtime_available():
        return False
    try:
        import transcribe_cpp
        return bool(transcribe_cpp.backend_available("vulkan"))
    except Exception as exc:
        logger.info("Vulkan check failed: %s", exc)
        return False


def _point_frozen_build_at_native_library() -> None:
    """A packaged app has no package metadata to discover the native library through."""
    if not hasattr(sys, "_MEIPASS") or os.environ.get("TRANSCRIBE_LIBRARY"):
        return
    bundled = Path(sys._MEIPASS) / "transcribe_cpp_native" / "_native" / "transcribe.dll"
    if bundled.is_file():
        os.environ["TRANSCRIBE_LIBRARY"] = str(bundled)


def runtime_available() -> bool:
    """True when the transcribe.cpp bindings and native libraries import."""
    global _RUNTIME_OK
    if _RUNTIME_OK is None:
        try:
            _point_frozen_build_at_native_library()
            import transcribe_cpp  # noqa: F401
            _RUNTIME_OK = True
        except Exception as exc:  # missing package or native library
            logger.info("transcribe.cpp unavailable: %s", exc)
            _RUNTIME_OK = False
    return _RUNTIME_OK


_NATIVE_LOG_LEVELS = {1: logging.DEBUG, 2: logging.WARNING, 3: logging.ERROR, 4: logging.DEBUG}


def _native_log(level: int, message: str) -> None:
    """transcribe.cpp logs every scheduler buffer at info level; keep that out of the console."""
    logger.log(_NATIVE_LOG_LEVELS.get(level, logging.DEBUG), "transcribe.cpp: %s", message.rstrip())


#: One second of faint noise: enough to run every part of the model once.
WARM_UP_SAMPLES = 16000


def _warm_up(session: Any) -> None:
    """Decode once offline and once as a stream right after loading.

    The first decode in a new process builds the GPU pipelines; for an app the
    driver has not seen before that took 6.8 s, measured on the first dictation of
    a fresh packaged build. Doing it here moves that wait to startup.
    """
    import time
    noise = (0.003 * np.random.default_rng(0).standard_normal(WARM_UP_SAMPLES)).astype(np.float32)
    started = time.perf_counter()
    session.run(noise)
    with session.stream() as stream:
        stream.feed(noise)
        stream.finalize()
    logger.info("Parakeet warm-up took %.0f ms", (time.perf_counter() - started) * 1000)


def _default_backend(path: str) -> Tuple[Any, Any]:
    _point_frozen_build_at_native_library()
    import transcribe_cpp
    transcribe_cpp.set_log_callback(_native_log)
    model = transcribe_cpp.Model(path)
    session = model.session()
    try:
        _warm_up(session)
    except Exception as exc:  # the first real dictation is only slower
        logger.warning("Parakeet warm-up failed: %s", exc)
    return model, session


class ParakeetStream:
    """One streaming decode. Feed PCM while recording, then finalize once."""

    def __init__(self, engine: "ParakeetEngine", ctx: Any):
        self._engine = engine
        self._ctx = ctx
        self._stream = ctx.__enter__()
        self.closed = False

    def feed(self, pcm: np.ndarray) -> None:
        with self._engine._lock:
            if self.closed:
                raise RuntimeError("Parakeet stream is closed")
            if len(pcm):
                self._stream.feed(np.ascontiguousarray(pcm, dtype=np.float32))

    def finalize(self) -> str:
        with self._engine._lock:
            if self.closed:
                raise RuntimeError("Parakeet stream is closed")
            try:
                self._stream.finalize()
                return (self._stream.snapshot().text or "").strip()
            finally:
                self._close_locked()

    def cancel(self) -> None:
        with self._engine._lock:
            self._close_locked()

    def _close_locked(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self._ctx.__exit__(None, None, None)
        except Exception as exc:
            logger.debug("Parakeet stream close failed: %s", exc)
        if self._engine._active_stream is self:
            self._engine._active_stream = None


class ParakeetEngine:
    """Loads the model once and serializes offline decodes and streams on one session."""

    def __init__(self, model_path: Optional[str] = None,
                 backend_factory: Optional[Callable[[str], Tuple[Any, Any]]] = None):
        self._model_path = model_path
        self._factory = backend_factory or _default_backend
        self._lock = threading.RLock()
        self._model: Any = None
        self._session: Any = None
        self._active_stream: Optional[ParakeetStream] = None

    def available(self) -> bool:
        if self._model is not None:
            return True
        return (self._model_path is not None or find_model() is not None) and (
            self._factory is not _default_backend or runtime_available())

    @property
    def backend(self) -> str:
        return str(getattr(self._model, "backend", "unloaded"))

    def load(self) -> None:
        with self._lock:
            if self._session is not None:
                return
            path = self._model_path or (str(find_model()) if find_model() else None)
            if not path:
                raise FileNotFoundError(f"{MODEL_FILENAME} is not installed")
            self._model, self._session = self._factory(path)
            logger.info("Parakeet loaded on %s", self.backend)

    def transcribe(self, audio: np.ndarray) -> str:
        self.load()
        with self._lock:
            if self._active_stream is not None:
                self._active_stream._close_locked()
            result = self._session.run(np.ascontiguousarray(audio, dtype=np.float32))
            return (getattr(result, "text", "") or "").strip()

    def start_stream(self) -> ParakeetStream:
        self.load()
        with self._lock:
            if self._active_stream is not None:
                self._active_stream._close_locked()
            stream = ParakeetStream(self, self._session.stream())
            self._active_stream = stream
            return stream

    def close(self) -> None:
        with self._lock:
            if self._active_stream is not None:
                self._active_stream._close_locked()
            closer = getattr(self._model, "close", None)
            if callable(closer):
                try:
                    closer()
                except Exception:
                    pass
            self._model = self._session = None


#: Newest audio left unfed while recording: resampling a growing snapshot can still
#: change its last few samples, and the final recording supplies them at stop.
LIVE_HOLD_BACK_SAMPLES = 800


#: A source returns the 16 kHz samples of a recording from a given index on, or None.
PcmSource = Callable[[int], Optional[np.ndarray]]


class StreamFeeder:
    """Feeds a growing recording into a stream while recording continues.

    `source(k)` returns the recording's 16 kHz samples from index k on. The feeder asks
    only for what it has not fed yet and leaves the newest samples for the next round,
    so every sample is fed once, in order, and never changes after it is fed.
    """

    def __init__(self, stream: ParakeetStream, source: PcmSource,
                 interval_sec: float = 0.25, stop_event: Optional[threading.Event] = None,
                 hold_back_samples: int = LIVE_HOLD_BACK_SAMPLES):
        self._stream = stream
        self._source = source
        self._interval = interval_sec
        self._stop = threading.Event()
        self._session_stop = stop_event
        self._hold_back = max(0, int(hold_back_samples))
        self._thread: Optional[threading.Thread] = None
        self._feed_lock = threading.Lock()
        self.fed_samples = 0
        self.failed = False

    def start(self) -> "StreamFeeder":
        self._thread = threading.Thread(target=self._run, name="FlowPilot-ParakeetFeeder", daemon=True)
        self._thread.start()
        return self

    def _feed_from(self, source: PcmSource, hold_back: int = 0) -> None:
        if self.failed:
            return
        with self._feed_lock:
            pending = source(self.fed_samples)
            if pending is None:
                return
            count = len(pending) - hold_back
            if count > 0:
                self._stream.feed(pending[:count])
                self.fed_samples += count

    def _session_over(self) -> bool:
        return self._session_stop is not None and self._session_stop.is_set()

    def _run(self) -> None:
        while not self._stop.wait(self._interval) and not self._session_over():
            try:
                self._feed_from(self._source, self._hold_back)
            except Exception as exc:
                logger.warning("Parakeet streaming stopped: %s", exc)
                self.failed = True
                return

    def _stop_thread(self) -> None:
        self._stop.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)

    def finish(self, final_source: Optional[PcmSource]) -> Optional[str]:
        """Feed the rest of the finished recording and return the text, or None."""
        self._stop_thread()
        try:
            if self.failed:
                raise RuntimeError("streaming failed earlier")
            if final_source is not None:
                self._feed_from(final_source)
            return self._stream.finalize()
        except Exception as exc:
            logger.warning("Parakeet streaming finalize failed; decoding offline: %s", exc)
            self._stream.cancel()
            return None

    def cancel(self) -> None:
        self._stop_thread()
        self._stream.cancel()
