"""English dictation with Parakeet Unified EN through transcribe.cpp.

Pins how the engine finds its model, decodes offline, keeps one stream at a time,
feeds only new audio while recording, finishes with the rest at stop, and falls back
to Whisper on any failure; how STTEngine routes English to it and other languages to
Whisper; and when the orchestrator still records a tail after stop.
"""

import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("FLOWPILOT_HEADLESS", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pytest

import engine.parakeet_engine as pe
from engine.parakeet_engine import (MODEL_DIR_NAME, MODEL_FILENAME, PARAKEET_MODEL_ID, ParakeetEngine,
                                    StreamFeeder, find_model)


# -- fakes for transcribe_cpp -------------------------------------------------

class FakeStream:
    def __init__(self, log):
        self.log = log
        self.fed = []
        self.finalized = False
        self.exited = False

    def feed(self, pcm):
        self.fed.append(np.asarray(pcm, dtype=np.float32).copy())

    def finalize(self):
        self.finalized = True

    def snapshot(self):
        n = sum(len(c) for c in self.fed)
        return SimpleNamespace(text=f" streamed {n} samples ")


class FakeStreamContext:
    def __init__(self, log):
        self.stream = FakeStream(log)
        self.log = log

    def __enter__(self):
        self.log.append("stream-open")
        return self.stream

    def __exit__(self, *exc):
        self.stream.exited = True
        self.log.append("stream-close")
        return False


class FakeSession:
    def __init__(self, log, fail_run=False):
        self.log = log
        self.fail_run = fail_run
        self.contexts = []

    def run(self, pcm):
        self.log.append(("run", len(pcm)))
        if self.fail_run:
            raise RuntimeError("vulkan device lost")
        return SimpleNamespace(text=f" offline {len(pcm)} samples ")

    def stream(self):
        ctx = FakeStreamContext(self.log)
        self.contexts.append(ctx)
        return ctx


def fake_backend(log, **kw):
    loads = []

    def factory(path):
        loads.append(path)
        session = FakeSession(log, **kw)
        return SimpleNamespace(backend="Vulkan0", close=lambda: log.append("model-close")), session

    factory.loads = loads
    return factory


# -- model discovery ---------------------------------------------------------

def test_model_is_found_beside_the_models_or_in_the_user_profile(tmp_path, monkeypatch):
    monkeypatch.delenv("FLOWPILOT_MODEL_DIR", raising=False)
    monkeypatch.setattr(pe.os.path, "expanduser", lambda p: p.replace("~", str(tmp_path / "home"), 1))
    assert find_model() is None
    user = tmp_path / "home" / ".flowpilot" / "models" / MODEL_DIR_NAME
    user.mkdir(parents=True)
    (user / MODEL_FILENAME).write_bytes(b"gguf")
    assert find_model() == user / MODEL_FILENAME
    env = tmp_path / "env" / MODEL_DIR_NAME
    env.mkdir(parents=True)
    (env / MODEL_FILENAME).write_bytes(b"gguf")
    monkeypatch.setenv("FLOWPILOT_MODEL_DIR", str(tmp_path / "env"))
    assert find_model() == env / MODEL_FILENAME


# -- the engine --------------------------------------------------------------

def test_offline_transcription_loads_once_and_strips_text(tmp_path):
    log = []
    factory = fake_backend(log)
    engine = ParakeetEngine(model_path=str(tmp_path / MODEL_FILENAME), backend_factory=factory)
    assert engine.transcribe(np.zeros(16000, dtype=np.float32)) == "offline 16000 samples"
    assert engine.transcribe(np.zeros(8000, dtype=np.float32)) == "offline 8000 samples"
    assert len(factory.loads) == 1
    assert engine.backend == "Vulkan0"


def test_a_new_stream_closes_the_previous_one(tmp_path):
    log = []
    engine = ParakeetEngine(model_path="m.gguf", backend_factory=fake_backend(log))
    first = engine.start_stream()
    second = engine.start_stream()
    assert first.closed and not second.closed
    assert log.count("stream-open") == 2 and log.count("stream-close") == 1


def test_offline_transcription_closes_an_open_stream(tmp_path):
    log = []
    engine = ParakeetEngine(model_path="m.gguf", backend_factory=fake_backend(log))
    stream = engine.start_stream()
    engine.transcribe(np.zeros(1600, dtype=np.float32))
    assert stream.closed
    assert log.index("stream-close") < log.index(("run", 1600))


def test_stream_finalize_returns_text_and_closes(tmp_path):
    log = []
    engine = ParakeetEngine(model_path="m.gguf", backend_factory=fake_backend(log))
    stream = engine.start_stream()
    stream.feed(np.zeros(1600, dtype=np.float32))
    stream.feed(np.zeros(800, dtype=np.float32))
    assert stream.finalize() == "streamed 2400 samples"
    assert stream.closed
    with pytest.raises(RuntimeError):
        stream.feed(np.zeros(10, dtype=np.float32))


def test_warm_up_runs_an_offline_decode_and_a_stream_once():
    log = []
    session = FakeSession(log)
    pe._warm_up(session)
    assert [e for e in log if isinstance(e, tuple)] == [("run", pe.WARM_UP_SAMPLES)]
    (ctx,) = session.contexts
    assert ctx.stream.finalized and ctx.stream.exited
    assert sum(len(c) for c in ctx.stream.fed) == pe.WARM_UP_SAMPLES


# -- feeding a growing recording ---------------------------------------------

class GrowingRecording:
    def __init__(self):
        self.audio = np.zeros(0, dtype=np.float32)

    def grow(self, n, value):
        self.audio = np.concatenate([self.audio, np.full(n, value, dtype=np.float32)])

    def since(self, k):
        return self.audio[k:].copy() if len(self.audio) else None


def _wait(pred, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.005)
    return False


def test_feeder_sends_only_new_audio_then_the_rest_at_stop():
    log = []
    engine = ParakeetEngine(model_path="m.gguf", backend_factory=fake_backend(log))
    stream = engine.start_stream()
    rec = GrowingRecording()
    feeder = StreamFeeder(stream, rec.since, interval_sec=0.01, hold_back_samples=0)
    feeder.start()
    rec.grow(1600, 0.1)
    assert _wait(lambda: feeder.fed_samples == 1600)
    rec.grow(800, 0.2)
    assert _wait(lambda: feeder.fed_samples == 2400)
    final = np.concatenate([rec.audio, np.full(400, 0.3, dtype=np.float32)])
    text = feeder.finish(lambda k: final[k:])
    assert text == "streamed 2800 samples"
    fed = np.concatenate(stream._stream.fed)
    np.testing.assert_array_equal(fed, final)  # every sample exactly once, in order


def test_feeder_never_feeds_a_shorter_final_recording_twice():
    log = []
    engine = ParakeetEngine(model_path="m.gguf", backend_factory=fake_backend(log))
    stream = engine.start_stream()
    rec = GrowingRecording()
    feeder = StreamFeeder(stream, rec.since, interval_sec=0.01, hold_back_samples=0)
    feeder.start()
    rec.grow(1600, 0.1)
    assert _wait(lambda: feeder.fed_samples == 1600)
    assert feeder.finish(lambda k: rec.audio[:1500][k:]) == "streamed 1600 samples"


def test_feeder_holds_back_the_newest_samples_until_stop():
    log = []
    engine = ParakeetEngine(model_path="m.gguf", backend_factory=fake_backend(log))
    stream = engine.start_stream()
    rec = GrowingRecording()
    feeder = StreamFeeder(stream, rec.since, interval_sec=0.01, hold_back_samples=800)
    feeder.start()
    rec.grow(3200, 0.1)
    assert _wait(lambda: feeder.fed_samples == 2400)
    time.sleep(0.05)
    assert feeder.fed_samples == 2400  # the last 800 wait for the final recording
    assert feeder.finish(rec.since) == "streamed 3200 samples"
    np.testing.assert_array_equal(np.concatenate(stream._stream.fed), rec.audio)


def test_feeder_thread_ends_with_the_recording_session():
    log = []
    engine = ParakeetEngine(model_path="m.gguf", backend_factory=fake_backend(log))
    stream = engine.start_stream()
    session_over = threading.Event()
    feeder = StreamFeeder(stream, lambda k: None, interval_sec=0.01, stop_event=session_over)
    feeder.start()
    session_over.set()
    feeder._thread.join(timeout=1.0)
    assert not feeder._thread.is_alive()
    assert feeder.finish(lambda k: np.full(1600, 0.1, dtype=np.float32)[k:]) == "streamed 1600 samples"


def test_feeder_failure_returns_none_and_closes_the_stream():
    log = []
    engine = ParakeetEngine(model_path="m.gguf", backend_factory=fake_backend(log))
    stream = engine.start_stream()

    def broken_finalize():
        raise RuntimeError("device lost")

    stream._stream.finalize = broken_finalize
    feeder = StreamFeeder(stream, lambda k: None, interval_sec=0.01)
    feeder.start()
    assert feeder.finish(lambda k: np.zeros(100, dtype=np.float32)[k:]) is None
    assert stream.closed


def test_cancelled_feeder_closes_the_stream():
    log = []
    engine = ParakeetEngine(model_path="m.gguf", backend_factory=fake_backend(log))
    stream = engine.start_stream()
    feeder = StreamFeeder(stream, lambda k: None, interval_sec=0.01)
    feeder.start()
    feeder.cancel()
    assert stream.closed and not stream._stream.finalized


# -- 16 kHz samples from a 48 or 44.1 kHz microphone -------------------------

def _recording_at(sr, seconds=3.0, seed=7):
    rng = np.random.default_rng(seed)
    t = np.arange(int(sr * seconds)) / sr
    voice = 0.2 * np.sin(2 * np.pi * 180 * t) + 0.1 * np.sin(2 * np.pi * 2300 * t)
    return (voice + 0.02 * rng.standard_normal(len(t))).astype(np.float32)


def _stream_from_recorder(sr, frame_sizes):
    """Record frame by frame, feeding like the live feeder, then finish from the final recording."""
    from engine.audio_recorder import AudioRecorder
    raw = _recording_at(sr)
    rec = AudioRecorder(sample_rate=16000)
    rec.capture_sample_rate = sr
    rec.capture_health_error = lambda: None  # no real microphone stream in this test
    rec.is_recording = True
    rec.audio_frames = []
    fed, pos, i = [], 0, 0
    while pos < len(raw):
        size = frame_sizes[i % len(frame_sizes)]
        rec.audio_frames.append(raw[pos:pos + size].reshape(-1, 1))
        pos += size
        i += 1
        if i % 7 == 0:  # the feeder wakes every few callbacks
            pending = rec.get_pcm16k_since(sum(len(c) for c in fed))
            if pending is not None and len(pending) > 800:
                fed.append(pending[:-800])
    assert rec.stop_recording() is not None
    rest = rec.get_pcm16k_since(sum(len(c) for c in fed), final=True)
    return raw, np.concatenate(fed + [rest])


@pytest.mark.parametrize("sr,frame_sizes", [(48000, [480, 512, 1024]), (44100, [441, 1000, 333]),
                                            (32000, [320, 700]), (16000, [160, 1024])])
def test_streamed_samples_equal_one_pass_over_the_whole_recording(sr, frame_sizes):
    from engine.audio_recorder import pcm16k_segment
    raw, streamed = _stream_from_recorder(sr, frame_sizes)
    whole = pcm16k_segment(raw, 0, len(raw), sr, 0)
    assert len(streamed) == len(whole) == ((len(raw) - 1) * 16000) // sr + 1
    np.testing.assert_allclose(streamed, whole, rtol=0, atol=1e-6)


def test_the_stream_filters_like_the_recorder_at_48khz():
    from engine.audio_recorder import pcm16k_segment, resample_audio
    raw = _recording_at(48000)[: 48000 * 3]  # a whole number of 16 kHz samples
    np.testing.assert_allclose(pcm16k_segment(raw, 0, len(raw), 48000, 0),
                               resample_audio(raw, 48000, 16000), rtol=0, atol=1e-6)


def test_no_samples_before_recording_or_after_the_last_one():
    from engine.audio_recorder import AudioRecorder
    rec = AudioRecorder(sample_rate=16000)
    assert rec.get_pcm16k_since(0) is None and rec.get_pcm16k_since(0, final=True) is None
    rec.capture_sample_rate = 48000
    rec.is_recording = True
    rec.audio_frames = [np.zeros((4800, 1), np.float32)]
    assert len(rec.get_pcm16k_since(0)) == 1600
    assert len(rec.get_pcm16k_since(1600)) == 0


def test_idle_unload_releases_parakeet_until_the_next_dictation():
    log = []
    engine = ParakeetEngine(model_path="m.gguf", backend_factory=fake_backend(log))
    stt = _stt({"local_model_size": PARAKEET_MODEL_ID}, engine)
    engine.load()
    assert stt.unload_model() is True
    assert engine._model is None and engine.available()
    assert "model-close" in log
    engine.transcribe(np.zeros(1600, np.float32))
    assert len(engine._factory.loads) == 2


# -- STTEngine routing --------------------------------------------------------

def _stt(config, parakeet):
    from engine.stt_engine import STTEngine
    stt = STTEngine(dict(config), personalization=SimpleNamespace(get_terms_list=lambda **kw: []))
    stt._parakeet = parakeet
    return stt


class FakeParakeet:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = 0

    def available(self):
        return True

    def transcribe(self, audio):
        self.calls += 1
        if self.fail:
            raise RuntimeError("vulkan device lost")
        return "Parakeet text."

    @property
    def backend(self):
        return "Vulkan0"


def test_english_goes_to_parakeet():
    stt = _stt({"local_model_size": PARAKEET_MODEL_ID, "language": "en"}, FakeParakeet())
    res = stt.transcribe(np.zeros(16000, dtype=np.float32), language="en")
    assert res["text"] == "Parakeet text."
    assert res["engine"] == "parakeet_unified_en"
    assert stt.uses_parakeet("en") and not stt.uses_parakeet("hi") and not stt.uses_parakeet("auto")


def test_other_languages_and_failures_use_whisper(monkeypatch):
    from engine.stt_engine import STTEngine
    whisper_calls = []
    monkeypatch.setattr(STTEngine, "_transcribe_local",
                        lambda self, audio, prompt, lang, task="transcribe", hotwords=None:
                        whisper_calls.append(lang) or {"text": f"whisper {lang}", "engine": "local_faster_whisper"})
    stt = _stt({"local_model_size": PARAKEET_MODEL_ID, "language": "en"}, FakeParakeet())
    assert stt.transcribe(np.zeros(1600, dtype=np.float32), language="hi")["text"] == "whisper hi"
    failing = _stt({"local_model_size": PARAKEET_MODEL_ID, "language": "en"}, FakeParakeet(fail=True))
    assert failing.transcribe(np.zeros(1600, dtype=np.float32), language="en")["text"] == "whisper en"
    assert whisper_calls == ["hi", "en"]


def test_whisper_falls_back_to_base_without_changing_the_choice(monkeypatch):
    from engine.stt_engine import STTEngine
    monkeypatch.setattr(STTEngine, "resolve_model_path", classmethod(lambda cls, size: f"models/faster-whisper-{size}"))
    monkeypatch.setattr(STTEngine, "is_model_available", classmethod(lambda cls, size: size != PARAKEET_MODEL_ID))
    built = []
    monkeypatch.setattr("engine.stt_engine.WhisperModel",
                        lambda target, **kw: built.append(os.path.basename(target)) or SimpleNamespace())
    stt = _stt({"local_model_size": PARAKEET_MODEL_ID, "device": "cpu", "compute_type": "int8"}, FakeParakeet())
    stt._get_local_model()
    assert built == ["faster-whisper-base"]
    assert stt.config["local_model_size"] == PARAKEET_MODEL_ID


def test_parakeet_counts_as_an_available_model(monkeypatch):
    from engine.stt_engine import STTEngine
    monkeypatch.setattr(pe, "find_model", lambda: Path("x.gguf"))
    monkeypatch.setattr(pe, "runtime_available", lambda: True)
    assert STTEngine.is_model_available(PARAKEET_MODEL_ID)
    monkeypatch.setattr(pe, "runtime_available", lambda: False)
    assert not STTEngine.is_model_available(PARAKEET_MODEL_ID)


# -- recording tail after stop ------------------------------------------------

def test_tail_is_recorded_only_while_speech_continues():
    from engine.orchestrator import post_roll_for_stop
    sr = 16000
    t = np.arange(int(0.5 * sr)) / sr
    speech = (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    silence = np.zeros(int(0.5 * sr), dtype=np.float32)
    assert post_roll_for_stop(np.concatenate([speech, silence]), 150.0, False) == 0.0
    assert post_roll_for_stop(np.concatenate([silence, speech]), 150.0, False) == 150.0
    assert post_roll_for_stop(None, 150.0, False) == 150.0
    assert post_roll_for_stop(np.concatenate([silence, speech]), 150.0, True) == 0.0


if __name__ == "__main__":
    sys.exit(int(pytest.main([__file__, "-q"])))
