"""Feature 28: Buffered capture with safe deferred microphone changes."""
import logging
import io
import time
import threading
import ctypes
import sys
import collections
import numpy as np
import sounddevice as sd
import soundfile as sf
from typing import Callable, Optional

logger = logging.getLogger("FlowPilot.AudioRecorder")

_RESAMPLE_FILTER_CACHE: dict = {}


def _get_lowpass_kernel(orig_sr: int, target_sr: int, num_taps: int = 95) -> np.ndarray:
    """Builds and caches a Blackman-windowed sinc anti-aliasing FIR filter."""
    key = (orig_sr, target_sr, num_taps)
    cached = _RESAMPLE_FILTER_CACHE.get(key)
    if cached is not None:
        return cached
    fc = 0.44 * (float(target_sr) / float(orig_sr))
    n = np.arange(num_taps, dtype=np.float64) - (num_taps - 1) / 2.0
    kernel = 2.0 * fc * np.sinc(2.0 * fc * n) * np.blackman(num_taps)
    kernel /= np.sum(kernel)
    kernel_f32 = kernel.astype(np.float32)
    if len(_RESAMPLE_FILTER_CACHE) > 16:
        _RESAMPLE_FILTER_CACHE.clear()
    _RESAMPLE_FILTER_CACHE[key] = kernel_f32
    return kernel_f32


def resample_audio(audio: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    """Anti-aliased windowed-sinc resampling for multi-device WASAPI audio compatibility."""
    if orig_sr == target_sr or len(audio) == 0:
        return audio
    duration = len(audio) / orig_sr
    target_len = max(1, int(round(duration * target_sr)))

    work = audio.astype(np.float32, copy=False)
    if orig_sr > target_sr and len(work) > 16:
        kernel = _get_lowpass_kernel(orig_sr, target_sr)
        if work.ndim == 2:
            work = np.column_stack(
                [np.convolve(work[:, ch], kernel, mode="same") for ch in range(work.shape[1])]
            ).astype(np.float32)
        else:
            work = np.convolve(work, kernel, mode="same").astype(np.float32)

        if orig_sr % target_sr == 0:
            step = orig_sr // target_sr
            decimated = work[::step]
            if len(decimated) == target_len:
                return np.ascontiguousarray(decimated, dtype=np.float32)

    orig_times = np.linspace(0, duration, len(work), endpoint=False)
    target_times = np.linspace(0, duration, target_len, endpoint=False)
    if work.ndim == 2:
        channels = [np.interp(target_times, orig_times, work[:, ch]) for ch in range(work.shape[1])]
        return np.column_stack(channels).astype(np.float32)
    return np.interp(target_times, orig_times, work).astype(np.float32)

TARGET_SR = 16000


def _mono(recording: np.ndarray) -> np.ndarray:
    if recording.ndim == 2 and recording.shape[1] > 1:
        recording = recording.mean(axis=1)
    return np.ascontiguousarray(recording.reshape(-1), dtype=np.float32)


def _raw_start_for(from_k: int, sr: int) -> int:
    """First capture-rate sample that 16 kHz sample `from_k` and its filter window depend on."""
    half = 0
    if sr > TARGET_SR:
        half = (len(_get_lowpass_kernel(sr, TARGET_SR)) - 1) // 2
    return max(0, (int(from_k) * sr) // TARGET_SR - half - 1)


def pcm16k_segment(raw_tail: np.ndarray, tail_start: int, n_total: int, sr: int, from_k: int) -> np.ndarray:
    """16 kHz samples k >= from_k of a capture-rate recording, on a fixed timeline.

    Sample k is read at source position k * sr / 16000 from the anti-aliased signal,
    which depends only on the source samples around it. So a sample computed while
    recording equals the same sample computed at stop, as long as it lies more than the
    filter's half-width before the end (the stream's hold-back covers that). Resampling
    each snapshot whole cannot promise this: its timeline depends on the snapshot length.
    `raw_tail` holds the source samples from `tail_start` (from _raw_start_for) to `n_total`.
    """
    from_k = int(from_k)
    if sr == TARGET_SR:
        return np.ascontiguousarray(raw_tail[max(0, from_k - tail_start):], dtype=np.float32)
    k_end = ((n_total - 1) * TARGET_SR) // sr + 1 if n_total > 0 else 0
    if from_k >= k_end or len(raw_tail) == 0:
        return np.empty(0, dtype=np.float32)
    work = raw_tail.astype(np.float32, copy=False)
    if sr > TARGET_SR and len(work) > 16:
        work = np.convolve(work, _get_lowpass_kernel(sr, TARGET_SR), mode="same").astype(np.float32)
    positions = np.arange(from_k, k_end, dtype=np.float64) * (sr / TARGET_SR) - tail_start
    return np.interp(positions, np.arange(len(work), dtype=np.float64), work).astype(np.float32)


class AudioRecorder:
    CAPTURE_STALL_SECONDS = 2.0
    STREAM_CLOSE_SECONDS = 1.0
    STREAM_OPEN_SECONDS = 8.0

    def __init__(self, sample_rate: int = 16000, channels: int = 1, device: Optional[int] = None, device_index: Optional[int] = None):
        self.sample_rate = sample_rate
        self.channels = channels
        self.device = device if device is not None else device_index
        self.capture_sample_rate = sample_rate
        self.is_recording = False
        self.is_muted = False
        self.audio_frames = []
        self.last_audio_array: Optional[np.ndarray] = None
        # The same recording at the capture rate, for streaming decoders (see pcm16k_segment).
        self.last_capture_array: Optional[np.ndarray] = None
        self.last_capture_rate = sample_rate
        self.stream: Optional[sd.InputStream] = None
        self.level_callback: Optional[Callable[[float], None]] = None
        self._lock = threading.RLock()

        # Pre-roll circular ring buffer (adaptive up to 0.85s on early speech onset; 0.35s quiet floor)
        self.preroll_seconds: float = 0.35
        self.preroll_max_seconds: float = 0.85
        self.enable_preroll: bool = True
        self._preroll_buffer: collections.deque = collections.deque()
        self._pending_device: Optional[int] = None
        self._device_change_pending: bool = False
        self._capture_error: Optional[str] = None
        self._last_callback_at: float = 0.0
        self._recording_started_at: float = 0.0
        self._stream_cleanup_failed: bool = False
        self._stop_event = threading.Event()
        # Readiness: a stream counts as capturing only after its own callback delivered frames.
        # Each opened stream gets a generation; detaching a stream retires its generation so
        # late callbacks from it are dropped. Guarded by _callback_lock, which is never held
        # while calling out (level callback) so it cannot deadlock with the recorder lock.
        self._callback_lock = threading.Lock()
        self._stream_generation: int = 0
        self._flowing_generation: int = -1

    def get_state(self) -> dict:
        """Returns the current state dictionary of the audio recorder."""
        return {
            "state": "recording" if self.is_recording else "idle",
            "is_recording": self.is_recording,
            "is_muted": bool(self.is_recording and self.is_muted),
            "sample_rate": self.sample_rate
        }

    def _ingest_frames(self, indata, frames, status) -> Optional[float]:
        """Record one callback buffer; return the level to report, or None.

        Touches only recorder state, so callers may hold _callback_lock around it.
        """
        try:
            self._last_callback_at = time.monotonic()
            if status:
                if self.is_recording:
                    self._capture_error = f"Microphone capture lost audio ({status}). Reconnect it and retry."

            if not self.is_recording:
                # Maintain rolling pre-roll buffer while idle so early speech onset is never clipped
                if self.enable_preroll and frames > 0:
                    self._preroll_buffer.append(indata.copy())
                    effective_window = (
                        max(self.preroll_seconds, self.preroll_max_seconds)
                        if abs(self.preroll_seconds - 0.35) < 1e-6
                        else self.preroll_seconds
                    )
                    max_chunks = max(1, int(round(self.capture_sample_rate * effective_window / frames)))
                    while len(self._preroll_buffer) > max_chunks:
                        self._preroll_buffer.popleft()
                return None

            # Hold to mute keeps the same healthy stream and session alive, but
            # deliberately excludes the muted interval from the final audio.
            # We still report a zero level so the UI reflects the muted state,
            # and we keep _last_callback_at fresh for disconnect detection.
            if self.is_muted:
                return 0.0

            self.audio_frames.append(indata.copy())
            rms = np.sqrt(np.mean(indata**2))
            return min(1.0, float(rms * 10.0))
        except Exception as exc:
            self._capture_error = f"Microphone capture callback failed ({type(exc).__name__}). Reconnect it and retry."
            return None

    def _report_level(self, level: Optional[float]) -> None:
        if level is None or not self.level_callback:
            return
        try:
            self.level_callback(level)
        except Exception as exc:
            self._capture_error = f"Microphone capture callback failed ({type(exc).__name__}). Reconnect it and retry."

    def _audio_callback(self, indata, frames, time_info, status):
        """Unbound callback (virtual inputs and tests); stream callbacks add a generation check."""
        with self._callback_lock:
            level = self._ingest_frames(indata, frames, status)
        self._report_level(level)

    def capture_health_error(self) -> Optional[str]:
        """Read callback health without taking the recorder lock or calling the driver."""
        if self._stream_cleanup_failed:
            return "Microphone driver did not release its stream. Restart FlowPilot before recording again."
        if not self.is_recording:
            return None
        if self._capture_error:
            return self._capture_error
        if self.stream is None:
            return "Microphone stream disappeared during recording. Reconnect it and retry."
        last_seen = max(self._recording_started_at, self._last_callback_at)
        if last_seen and time.monotonic() - last_seen > self.CAPTURE_STALL_SECONDS:
            return "Microphone stopped delivering audio. Reconnect it and retry."
        return None

    def opening_error(self) -> Optional[str]:
        """Error the current stream reported while opening (status flag or callback failure)."""
        if self._stream_cleanup_failed:
            return self.capture_health_error()
        return self._capture_error

    def has_healthy_hot_stream(self) -> bool:
        """Return True only if an open pre-roll stream is active and not stalled."""
        if not self.stream or not getattr(self.stream, "active", False):
            return False
        if self._stream_cleanup_failed or self._capture_error:
            return False
        if self._last_callback_at > 0 and (time.monotonic() - self._last_callback_at) > self.CAPTURE_STALL_SECONDS:
            return False
        return True

    def _release_stream_bounded(self, stream) -> bool:
        """Keep an unresponsive PortAudio driver off the Qt and dictation threads."""
        finished = threading.Event()
        close_failed = threading.Event()

        def release():
            com_initialized = False
            if sys.platform == "win32":
                try:
                    ctypes.windll.ole32.CoInitializeEx(None, 0)
                    com_initialized = True
                except Exception:
                    pass
            try:
                if hasattr(stream, "abort"):
                    stream.abort()
                else:
                    stream.stop()
            except Exception as exc:
                logger.warning("Microphone stream abort failed: %s", exc)
            try:
                stream.close()
            except Exception as exc:
                close_failed.set()
                logger.warning("Microphone stream close failed: %s", exc)
            finally:
                if com_initialized:
                    try:
                        ctypes.windll.ole32.CoUninitialize()
                    except Exception:
                        pass
                finished.set()

        threading.Thread(target=release, daemon=True, name="FlowPilot-MicRelease").start()
        if not finished.wait(self.STREAM_CLOSE_SECONDS):
            self._stream_cleanup_failed = True
            logger.error("Microphone driver did not release its stream within %.1f seconds", self.STREAM_CLOSE_SECONDS)
            return False
        if close_failed.is_set():
            self._stream_cleanup_failed = True
            return False
        return True

    def _stream_callback_for_new_stream(self):
        """Callback bound to one stream generation.

        A callback from a closed or replaced stream is dropped before it can change
        readiness, stall detection, capture errors or the audio buffers.
        """
        with self._callback_lock:
            self._stream_generation += 1
            generation = self._stream_generation

        def callback(indata, frames, time_info, status):
            with self._callback_lock:
                if generation != self._stream_generation:
                    return
                if frames > 0:
                    self._flowing_generation = generation
                level = self._ingest_frames(indata, frames, status)
            self._report_level(level)
        return callback

    def _detach_stream(self):
        """Take the current stream out of service; its late callbacks are ignored from now on."""
        with self._callback_lock:
            stream = self.stream
            self.stream = None
            self._stream_generation += 1
        return stream

    def is_audio_flowing(self) -> bool:
        """True only when the current stream has delivered audio frames without a capture error."""
        stream = self.stream
        return (stream is not None and bool(getattr(stream, "active", False))
                and self._flowing_generation == self._stream_generation
                and not self._capture_error)

    def wait_for_audio(self, timeout: float, should_abort: Optional[Callable[[], bool]] = None) -> bool:
        """Wait until the current stream delivers frames; False on timeout, abort or capture error."""
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            if self.is_audio_flowing():
                return True
            if self._capture_error or self._stream_cleanup_failed:
                return False
            if should_abort is not None and should_abort():
                return False
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.005)

    def _open_stream_negotiated(self):
        """Open the device at the target format, falling back to its native format.

        Used by both standby warmup and recording so a 48 kHz-only endpoint behaves
        the same in both. Sets capture_sample_rate to the rate actually opened.
        """
        self.capture_sample_rate = self.sample_rate
        try:
            return self._open_stream_bounded(self.sample_rate)
        except Exception as first_error:
            if self._stream_cleanup_failed:
                raise
            try:
                dev_info = sd.query_devices(self.device, "input")
                native_sr = int(dev_info.get("default_samplerate", 44100))
                max_ch = int(dev_info.get("max_input_channels", self.channels) or self.channels)
            except Exception:
                raise first_error
            candidates = []
            if native_sr > 0 and native_sr != self.sample_rate:
                candidates.append((native_sr, self.channels))
            if max_ch > self.channels:
                candidates.append((native_sr if native_sr > 0 else self.sample_rate, min(2, max_ch)))
            for cand_sr, cand_ch in candidates:
                try:
                    print(f"[Audio] Target format ({self.sample_rate}Hz, {self.channels}ch) rejected. "
                          f"Falling back to native ({cand_sr}Hz, {cand_ch}ch) with dynamic resampling.")
                    self.capture_sample_rate = cand_sr
                    return self._open_stream_bounded(cand_sr, channels=cand_ch)
                except Exception:
                    if self._stream_cleanup_failed:
                        break
            self.capture_sample_rate = self.sample_rate
            raise first_error

    def _open_stream_bounded(self, sample_rate: int, channels: Optional[int] = None):
        """Open PortAudio outside the recorder lock's thread with a hard deadline."""
        finished = threading.Event()
        result_lock = threading.Lock()
        result = {"stream": None, "error": None, "cancelled": False}
        stream_channels = self.channels if channels is None else channels
        stream_callback = self._stream_callback_for_new_stream()

        def open_stream():
            com_initialized = False
            if sys.platform == "win32":
                try:
                    ctypes.windll.ole32.CoInitializeEx(None, 0)
                    com_initialized = True
                except Exception:
                    pass
            stream = None
            error = None
            try:
                stream = sd.InputStream(
                    samplerate=sample_rate, channels=stream_channels, dtype="float32",
                    device=self.device, callback=stream_callback,
                )
                stream.start()
            except Exception as exc:
                error = exc
            with result_lock:
                if result["cancelled"] or error is not None:
                    stale_stream = stream
                else:
                    stale_stream = None
                    result["stream"] = stream
                result["error"] = error
            if stale_stream is not None:
                self._release_stream_bounded(stale_stream)
            if com_initialized:
                try:
                    ctypes.windll.ole32.CoUninitialize()
                except Exception:
                    pass
            finished.set()

        threading.Thread(target=open_stream, daemon=True, name="FlowPilot-MicOpen").start()
        if not finished.wait(self.STREAM_OPEN_SECONDS):
            with result_lock:
                result["cancelled"] = True
                late_stream = result["stream"]
                result["stream"] = None
            if late_stream is not None:
                self._release_stream_bounded(late_stream)
            self._stream_cleanup_failed = True
            raise RuntimeError(
                f"Microphone driver did not open within {self.STREAM_OPEN_SECONDS:g} seconds. "
                "Restart FlowPilot before recording again."
            )
        if result["error"] is not None:
            raise result["error"]
        return result["stream"]

    def _warmup_stream_locked(self):
        if self._stream_cleanup_failed:
            logger.warning("Microphone warmup refused after an unresponsive driver shutdown")
            return
        if self.device is not None and self.device < 0:
            print(f"[Audio] Selected audio device is missing/disconnected (device={self.device}). Warmup stream skipped.")
            return
        if self.stream and getattr(self.stream, "active", False):
            return
        try:
            self.stream = self._open_stream_negotiated()
            print(f"[Audio] Pre-roll stream warmed up and monitoring on device {self.device} "
                  f"({self.capture_sample_rate}Hz).")
        except Exception as exc:
            failed_stream = self._detach_stream()
            if failed_stream:
                self._release_stream_bounded(failed_stream)
            logger.warning("Microphone warmup deferred: %s", exc)

    def warmup_stream(self):
        """Pre-arms the PortAudio stream at startup so recording starts with zero latency and hot pre-roll."""
        with self._lock:
            self._warmup_stream_locked()

    def _select_preroll_frames(self) -> list:
        """Selects adaptive pre-roll frames: up to 0.85s when early speech precedes hotkey, else 0.35s."""
        if not self._preroll_buffer:
            return []
        chunks = list(self._preroll_buffer)
        if abs(self.preroll_seconds - 0.35) > 1e-6:
            return chunks

        min_tail_samples = int(round(self.capture_sample_rate * self.preroll_seconds))
        acc_tail = 0
        tail_start_idx = len(chunks)
        while tail_start_idx > 0 and acc_tail < min_tail_samples:
            tail_start_idx -= 1
            acc_tail += len(chunks[tail_start_idx])

        if tail_start_idx == 0:
            return chunks

        rms_vals = [float(np.sqrt(np.mean(c.astype(np.float32) ** 2))) for c in chunks]
        sorted_rms = sorted(rms_vals)
        p10_floor = sorted_rms[max(0, int(0.10 * (len(sorted_rms) - 1)))]
        speech_thresh = max(0.008, min(p10_floor, 0.012) * 2.5)

        pad_samples = int(round(self.capture_sample_rate * 0.14))
        for idx in range(tail_start_idx):
            if rms_vals[idx] >= speech_thresh:
                start_idx = idx
                acc_pad = 0
                while start_idx > 0 and acc_pad < pad_samples:
                    start_idx -= 1
                    acc_pad += len(chunks[start_idx])
                return chunks[start_idx:]
        return chunks[tail_start_idx:]

    def start_recording(self):
        self._stop_event.clear()
        with self._lock:
            if self.is_recording:
                return
            if self.sample_rate <= 0:
                raise ValueError(f"Invalid sample rate: {self.sample_rate}")
            if self.device is not None and self.device < 0:
                self.is_recording = False
                raise RuntimeError(f"Selected audio input device is missing or disconnected (device={self.device}).")
            if self._stream_cleanup_failed:
                raise RuntimeError(self.capture_health_error())
            self._capture_error = None
            self.is_muted = False
            self._recording_started_at = time.monotonic()

            # 1. If stream is already hot and running (and not stalled by an idle unplug), start immediately!
            if self.has_healthy_hot_stream():
                if self.enable_preroll and self._preroll_buffer:
                    self.audio_frames = self._select_preroll_frames()
                    self._preroll_buffer.clear()
                else:
                    self.audio_frames = []
                self.last_audio_array = self.last_capture_array = None
                self.is_recording = True
                print(f"[Audio] Recording started with hot stream (pre-roll: {len(self.audio_frames)} chunks)...")
                return

            # 2. Otherwise start a new stream
            if self.stream:
                stale_stream = self._detach_stream()
                if not self._release_stream_bounded(stale_stream):
                    raise RuntimeError(self.capture_health_error())

            if self.enable_preroll and self._preroll_buffer:
                self.audio_frames = self._select_preroll_frames()
                self._preroll_buffer.clear()
            else:
                self.audio_frames = []
            self.last_audio_array = self.last_capture_array = None
            self.is_recording = True

            try:
                # Target format first (16 kHz), then the device's native format.
                self.stream = self._open_stream_negotiated()
                self._recording_started_at = time.monotonic()
                print(f"[Audio] Recording started ({self.capture_sample_rate}Hz)...")
            except Exception as e:
                self.is_recording = False
                if self._stream_cleanup_failed:
                    raise RuntimeError(self.capture_health_error()) from e
                failed_stream = self._detach_stream()
                if failed_stream and not self._release_stream_bounded(failed_stream):
                    raise RuntimeError(self.capture_health_error()) from e
                print(f"[Audio Error] Failed to start stream: {e}")
                raise e

    def stop_recording(self, keep_stream_alive: bool = True, post_roll_ms: float = 0.0) -> Optional[bytes]:
        if post_roll_ms > 0 and self.is_recording and not self._stream_cleanup_failed:
            self._stop_event.wait(timeout=max(0.01, float(post_roll_ms) / 1000.0))
        with self._lock:
            health_error = None
            try:
                if not self.is_recording and not self.stream:
                    return None
                health_error = self.capture_health_error()
                self.is_recording = False
                self.is_muted = False
                if (not keep_stream_alive or health_error) and self.stream:
                    old_stream = self._detach_stream()
                    if not self._release_stream_bounded(old_stream):
                        health_error = self.capture_health_error()
                if health_error:
                    self.audio_frames = []
                    self.last_audio_array = self.last_capture_array = None
                    raise RuntimeError(health_error)

                if not self.audio_frames:
                    print("[Audio] No audio frames captured.")
                    self.last_audio_array = self.last_capture_array = None
                    return None

                # Concatenate frames and downmix multi-channel WASAPI capture to mono if needed
                recording = np.concatenate(self.audio_frames, axis=0)
                self.audio_frames = []
                if recording.ndim == 2 and recording.shape[1] > 1 and self.channels == 1:
                    recording = np.mean(recording, axis=1, keepdims=True).astype(np.float32)

                # Check duration
                duration = len(recording) / self.capture_sample_rate
                if duration < 0.3:
                    print(f"[Audio] Recording too short ({duration:.2f}s). Ignoring.")
                    self.last_audio_array = self.last_capture_array = None
                    return None

                self.last_capture_array = _mono(recording)
                self.last_capture_rate = self.capture_sample_rate

                # Resample to standard 16kHz if captured at fallback native rate
                if self.capture_sample_rate != self.sample_rate:
                    recording = resample_audio(recording, self.capture_sample_rate, self.sample_rate)

                # Store 1D contiguous float32 numpy array at 16kHz for zero-copy faster-whisper inference
                clean_arr = np.ascontiguousarray(recording.squeeze(), dtype=np.float32)
                self.last_audio_array = clean_arr

                # Convert to 16-bit PCM WAV in-memory buffer
                buffer = io.BytesIO()
                sf.write(buffer, recording, self.sample_rate, format="WAV", subtype="PCM_16")
                wav_bytes = buffer.getvalue()
                print(f"[Audio] Captured {duration:.2f}s of audio ({len(wav_bytes)} bytes)")
                return wav_bytes
            finally:
                if (getattr(self, "_device_change_pending", False)
                        and not self._stream_cleanup_failed and not health_error):
                    pending = self._pending_device
                    self._device_change_pending = False
                    self._pending_device = None
                    self.set_device(pending, warmup=keep_stream_alive)

    def set_device(self, device: Optional[int], defer_if_recording: bool = False, *, warmup: bool = True):
        """Updates the input audio capture device and dynamically re-warms the stream."""
        with self._lock:
            if self.device == device and ((self.stream and getattr(self.stream, "active", False))
                                          or (defer_if_recording and self.is_recording)):
                self._device_change_pending = False
                self._pending_device = None
                return
            if defer_if_recording and self.is_recording:
                print(f"[Audio] Recording active; deferring audio device switch to index {device} until recording stops.")
                self._pending_device = device
                self._device_change_pending = True
                return
            self.device = device
            self._pending_device = None
            self._device_change_pending = False
            was_recording = self.is_recording
            existing_frames = list(self.audio_frames) if was_recording else []
            if self.stream:
                old_stream = self._detach_stream()
                if not self._release_stream_bounded(old_stream):
                    raise RuntimeError(self.capture_health_error())
            self._preroll_buffer.clear()
            if self.device is not None and self.device < 0:
                print(f"[Audio] Input device switched to missing/disconnected state (device={self.device}).")
                if was_recording:
                    self.is_recording = False
                return
            if was_recording:
                self.is_recording = False
                self.start_recording()
                # Preserve all audio frames captured prior to the device switch
                self.audio_frames = existing_frames + self.audio_frames
            elif warmup:
                self._warmup_stream_locked()

    def set_muted(self, muted: bool) -> bool:
        """Temporarily exclude callback frames without ending the recording session."""
        with self._lock:
            if not self.is_recording:
                self.is_muted = False
                return False
            self.is_muted = bool(muted)
            logger.info("Recording mute %s", "enabled" if self.is_muted else "disabled")
            return self.is_muted

    def release_idle_stream(self) -> bool:
        """Releases a hot pre-roll stream while idle so OS audio endpoints can sleep."""
        with self._lock:
            if self.is_recording or self.stream is None:
                return False
            old_stream = self._detach_stream()
            self._last_callback_at = 0.0
            self._preroll_buffer.clear()
            return self._release_stream_bounded(old_stream)

    def close(self):
        self._stop_event.set()
        """Cleanly terminates and releases the underlying audio device."""
        with self._lock:
            self.is_recording = False
            self.is_muted = False
            self._device_change_pending = False
            self._pending_device = None
            self._last_callback_at = 0.0
            self._capture_error = None
            if self.stream:
                old_stream = self._detach_stream()
                self._release_stream_bounded(old_stream)
            self._preroll_buffer.clear()

    def get_last_audio_array(self) -> Optional[np.ndarray]:
        """Returns the last captured audio as a 1D float32 numpy array at 16kHz."""
        with self._lock:
            return getattr(self, "last_audio_array", None)

    def get_pcm16k_since(self, from_k: int, final: bool = False) -> Optional[np.ndarray]:
        """16 kHz samples from index `from_k` on, of the active recording or, with `final`,
        of the last one. Each sample is the same whenever it is computed (pcm16k_segment)."""
        with self._lock:
            if final:
                raw_all, sr = self.last_capture_array, self.last_capture_rate
                if raw_all is None:
                    return None
                n_total = len(raw_all)
                tail_start = min(n_total, _raw_start_for(from_k, sr))
                raw_tail = raw_all[tail_start:]
            else:
                if not self.is_recording or not self.audio_frames:
                    return None
                sr = self.capture_sample_rate
                n_total = sum(len(f) for f in self.audio_frames)
                tail_start = min(n_total, _raw_start_for(from_k, sr))
                tail, have = [], 0
                for frame in reversed(self.audio_frames):
                    if have >= n_total - tail_start:
                        break
                    tail.append(frame)
                    have += len(frame)
        if not final:
            raw_tail = _mono(np.concatenate(tail[::-1], axis=0)) if tail else np.empty(0, np.float32)
            raw_tail = raw_tail[len(raw_tail) - (n_total - tail_start):]
        return pcm16k_segment(raw_tail, tail_start, n_total, sr, from_k)

    def get_recent_audio(self, seconds: float) -> Optional[np.ndarray]:
        """The last `seconds` of the active recording as 16kHz mono float32, copying only those frames."""
        with self._lock:
            if not self.is_recording or not self.audio_frames:
                return None
            needed = int(seconds * self.capture_sample_rate)
            tail, have = [], 0
            for frame in reversed(self.audio_frames):
                tail.append(frame)
                have += len(frame)
                if have >= needed:
                    break
            cap_sr = self.capture_sample_rate
            target_sr = self.sample_rate
            ch = self.channels
        recording = np.concatenate(tail[::-1], axis=0)[-needed:] if needed > 0 else np.empty((0,), np.float32)
        if recording.ndim == 2 and recording.shape[1] > 1 and ch == 1:
            recording = np.mean(recording, axis=1, keepdims=True).astype(np.float32)
        if cap_sr != target_sr:
            recording = resample_audio(recording, cap_sr, target_sr)
        return np.ascontiguousarray(recording.squeeze(), dtype=np.float32).reshape(-1)

    def get_active_recording_snapshot(self) -> Optional[np.ndarray]:
        """Returns a non-destructive 16kHz mono float32 copy of audio captured so far during active recording."""
        with self._lock:
            if not self.is_recording or not self.audio_frames:
                return None
            frames_copy = list(self.audio_frames)
            cap_sr = self.capture_sample_rate
            target_sr = self.sample_rate
            ch = self.channels
        recording = np.concatenate(frames_copy, axis=0)
        if recording.ndim == 2 and recording.shape[1] > 1 and ch == 1:
            recording = np.mean(recording, axis=1, keepdims=True).astype(np.float32)
        if cap_sr != target_sr:
            recording = resample_audio(recording, cap_sr, target_sr)
        return np.ascontiguousarray(recording.squeeze(), dtype=np.float32)
