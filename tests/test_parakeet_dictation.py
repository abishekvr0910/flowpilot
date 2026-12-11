"""Dictation through the orchestrator when English is decoded while it is recorded.

Pins that the streamed text is what gets typed, that an empty or failed stream falls
back to a full decode, that cancelling closes the stream, that the stream only attaches
to a session that is still recording, and that a quiet stop does not wait for a tail.
"""

import copy
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("FLOWPILOT_HEADLESS", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pytest

SR = 16000


class FakeFeeder:
    def __init__(self, text):
        self.text = text
        self.finished_with = None
        self.cancelled = False
        self.fed_samples = 8000

    def finish(self, source):
        self.finished_with = source(self.fed_samples)
        return self.text

    def cancel(self):
        self.cancelled = True


class StubRecorder:
    is_recording = False
    is_muted = False
    level_callback = None

    def __init__(self, recent):
        self.recent = recent
        self.post_rolls = []
        self.audio = np.full(SR, 0.1, dtype=np.float32)

    def get_recent_audio(self, seconds):
        return self.recent

    def get_pcm16k_since(self, k, final=False):
        return self.audio[k:] if final else None

    def stop_recording(self, post_roll_ms=0.0):
        self.post_rolls.append(post_roll_ms)
        return b"RIFF0000WAVEfmt "

    def get_last_audio_array(self):
        return self.audio

    def release_idle_stream(self):
        return False

    def close(self):
        pass


class StubSTT:
    def __init__(self, text="whisper words", stream=None):
        self.text = text
        self.calls = 0
        self.stream = stream

    def preload_model(self):
        return None

    def unload_model(self):
        return None

    def uses_parakeet(self, language):
        return language == "en"

    def start_parakeet_stream(self, language):
        return self.stream

    def transcribe(self, *args, **kwargs):
        self.calls += 1
        return {"text": self.text, "detected_language": "en", "engine": "stub"}


@pytest.fixture()
def isolated_config():
    with tempfile.TemporaryDirectory(prefix="fp_parakeet_orch_") as tmp:
        root = Path(tmp)
        cfg_dir = root / "cfg"
        cfg_dir.mkdir()
        env = {
            "HOME": str(root / "home"), "USERPROFILE": str(root / "home"),
            "FLOWPILOT_CONFIG_DIR": str(cfg_dir), "FLOWPILOT_CONFIG_FILE": str(cfg_dir / "config.json"),
            "FLOWPILOT_HEADLESS": "1",
        }
        with patch.dict(os.environ, env):
            from engine.config import DEFAULT_CONFIG, save_config
            cfg = copy.deepcopy(DEFAULT_CONFIG)
            cfg.update({
                "save_history_text": False, "smart_pause_during_calls": False, "sound_effects_enabled": False,
                "local_text_repair_enabled": False, "auto_detect_active_app": False,
                "idle_model_unload_sec": 0.0, "idle_mic_backoff_sec": 0.0, "language": "en",
                "active_tone_mode": "professional", "post_roll_ms": 150,
            })
            save_config(cfg)
            yield
            from engine.user_transforms import UserTransformManager
            UserTransformManager._shutdown_singleton()
            UserTransformManager._instance = None


def _orchestrator(recorder, stt):
    from engine.orchestrator import FlowOrchestrator
    from engine.text_injector import InjectionResult, InjectionStatus, TextInjector

    typed = []

    def fake_inject(text, target_hwnd=None, verify_confirmation=True):
        typed.append(text)
        return InjectionResult(status=InjectionStatus.SENT_UNVERIFIED, chars_sent=len(text), target_hwnd=target_hwnd)

    patches = [
        patch("engine.orchestrator.AudioRecorder", return_value=recorder),
        patch("engine.orchestrator.STTEngine", return_value=stt),
        patch("engine.orchestrator.AudioDucker"),
        patch("engine.orchestrator.AudioFeedback"),
        patch.object(TextInjector, "inject_with_status", side_effect=fake_inject),
    ]
    for p in patches:
        p.start()
    orch = FlowOrchestrator()
    return orch, typed, patches


def _recording_session(orch):
    from engine.orchestrator import AppState
    from engine.session import DictationSession, SessionState
    session = DictationSession(target_window_info={"process_name": "notepad.exe", "title": "Draft.txt"},
                               tone_mode="professional")
    session.language = "en"
    session.transition_to(SessionState.RECORDING)
    orch._current_session = session
    orch.state = AppState.RECORDING
    return session


def _stop_and_wait(orch, typed, *, is_silence_stop=False):
    orch.stop_dictation_and_process(is_silence_stop=is_silence_stop)
    deadline = time.perf_counter() + 10.0
    while orch.is_processing and time.perf_counter() < deadline:
        time.sleep(0.02)


def _close(orch, patches):
    try:
        orch.stop()
    finally:
        for p in reversed(patches):
            p.stop()


def test_streamed_text_is_typed_without_a_second_decode(isolated_config):
    recorder = StubRecorder(recent=np.zeros(4000, dtype=np.float32))
    stt = StubSTT()
    orch, typed, patches = _orchestrator(recorder, stt)
    try:
        session = _recording_session(orch)
        feeder = FakeFeeder("streamed words here")
        session.parakeet_feeder = feeder
        _stop_and_wait(orch, typed)
    finally:
        _close(orch, patches)
    assert typed == ["Streamed words here."]
    assert stt.calls == 0
    np.testing.assert_array_equal(feeder.finished_with, recorder.audio[8000:])  # only the unfed rest
    assert recorder.post_rolls == [0.0]  # the speaker had already stopped


def test_an_empty_stream_falls_back_to_a_full_decode(isolated_config):
    t = np.arange(4000) / SR
    still_talking = (0.2 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    recorder = StubRecorder(recent=still_talking)
    stt = StubSTT(text="whisper words")
    orch, typed, patches = _orchestrator(recorder, stt)
    try:
        session = _recording_session(orch)
        session.parakeet_feeder = FakeFeeder("")
        _stop_and_wait(orch, typed)
    finally:
        _close(orch, patches)
    assert typed == ["Whisper words."]
    assert stt.calls == 1
    assert recorder.post_rolls == [150.0]  # still speaking at stop keeps the tail


def test_cancel_closes_the_stream(isolated_config):
    recorder = StubRecorder(recent=None)
    orch, typed, patches = _orchestrator(recorder, StubSTT())
    try:
        session = _recording_session(orch)
        feeder = FakeFeeder("never typed")
        session.parakeet_feeder = feeder
        orch.cancel_dictation(reason="user_cancelled")
        deadline = time.perf_counter() + 2.0
        while not feeder.cancelled and time.perf_counter() < deadline:
            time.sleep(0.01)
    finally:
        _close(orch, patches)
    assert feeder.cancelled and typed == []
    assert getattr(session, "parakeet_feeder", None) is None


def test_stream_attaches_only_while_the_session_is_still_recording(isolated_config):
    from engine.orchestrator import AppState
    from engine.parakeet_engine import StreamFeeder

    class Stream:
        def __init__(self):
            self.cancelled = False

        def feed(self, pcm):
            pass

        def finalize(self):
            return "x"

        def cancel(self):
            self.cancelled = True

    recorder = StubRecorder(recent=None)
    live_stream, late_stream = Stream(), Stream()
    stt = StubSTT(stream=live_stream)
    orch, typed, patches = _orchestrator(recorder, stt)
    try:
        session = _recording_session(orch)
        stop = threading.Event()
        assert orch._uses_parakeet_stream(session)
        orch._start_stream_feeder(session, stop)
        deadline = time.perf_counter() + 2.0
        while getattr(session, "parakeet_feeder", None) is None and time.perf_counter() < deadline:
            time.sleep(0.01)
        assert isinstance(session.parakeet_feeder, StreamFeeder)
        stop.set()
        orch._cancel_stream_feeder(session)
        assert live_stream.cancelled

        stt.stream = late_stream
        orch.state = AppState.STOPPING_RECORDING  # stop arrived before the stream was ready
        orch._start_stream_feeder(session, threading.Event())
        deadline = time.perf_counter() + 2.0
        while not late_stream.cancelled and time.perf_counter() < deadline:
            time.sleep(0.01)
        assert late_stream.cancelled
        assert getattr(session, "parakeet_feeder", None) is None
    finally:
        _close(orch, patches)


def test_translation_never_streams(isolated_config):
    orch, typed, patches = _orchestrator(StubRecorder(recent=None), StubSTT())
    try:
        session = _recording_session(orch)
        session.task = "translate"
        assert not orch._uses_parakeet_stream(session)
        session.task = "transcribe"
        session.language = "ta"
        assert not orch._uses_parakeet_stream(session)
    finally:
        _close(orch, patches)


# -- Settings -----------------------------------------------------------------

@pytest.fixture()
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _settings(config, installed, runtime, tmp_path):
    from engine.parakeet_engine import PARAKEET_MODEL_ID
    from engine.personalization import PersonalizationEngine
    from engine.stt_engine import STTEngine
    from ui.settings_dialog import SettingsDialog
    real_available = STTEngine.is_model_available.__func__

    def available(cls, size):
        if size == PARAKEET_MODEL_ID:
            return installed and runtime
        return real_available(cls, size)

    saved = []
    with patch.object(STTEngine, "is_model_available", classmethod(available)), \
         patch("engine.parakeet_engine.runtime_available", return_value=runtime):
        dialog = SettingsDialog(dict(config), on_save=saved.append,
                                personalization=PersonalizationEngine(storage_path=tmp_path / "p.json"))
        dialog.saved = saved
    return dialog, available


def _save(dialog, available):
    from engine.stt_engine import STTEngine
    with patch.object(STTEngine, "is_model_available", classmethod(available)), \
         patch.object(type(dialog), "_test_current_hotkey", return_value=True), \
         patch("ui.settings_dialog.QMessageBox.information"), \
         patch("ui.settings_dialog.QMessageBox.warning") as warned:
        dialog._save_settings()
    return warned


def test_settings_saves_parakeet_when_it_is_installed(qapp, tmp_path):
    from engine.config import DEFAULT_CONFIG
    from engine.parakeet_engine import PARAKEET_MODEL_ID
    dialog, available = _settings(dict(DEFAULT_CONFIG, language="en"), installed=True, runtime=True, tmp_path=tmp_path)
    idx = dialog._parakeet_index()
    assert idx >= 0 and dialog.combo_model.model().item(idx).isEnabled()
    assert "(installed)" in dialog.combo_model.itemText(idx)
    dialog.combo_model.setCurrentIndex(idx)
    warned = _save(dialog, available)
    assert not warned.called
    assert dialog.saved and dialog.saved[-1]["local_model_size"] == PARAKEET_MODEL_ID


def test_settings_asks_for_the_download_before_saving_parakeet(qapp, tmp_path):
    from engine.config import DEFAULT_CONFIG
    dialog, available = _settings(dict(DEFAULT_CONFIG, language="en"), installed=False, runtime=True, tmp_path=tmp_path)
    idx = dialog._parakeet_index()
    assert "(download required)" in dialog.combo_model.itemText(idx)
    from engine.stt_engine import STTEngine
    with patch.object(STTEngine, "is_model_available", classmethod(available)):
        dialog.combo_model.setCurrentIndex(idx)
    assert not dialog.btn_download_parakeet.isHidden()
    warned = _save(dialog, available)
    assert warned.called and not dialog.saved


def test_settings_disables_parakeet_without_its_runtime(qapp, tmp_path):
    from engine.config import DEFAULT_CONFIG
    dialog, _ = _settings(dict(DEFAULT_CONFIG, language="en"), installed=False, runtime=False, tmp_path=tmp_path)
    assert not dialog.combo_model.model().item(dialog._parakeet_index()).isEnabled()


def test_settings_shows_parakeet_as_current_when_configured(qapp, tmp_path):
    from engine.config import DEFAULT_CONFIG
    from engine.parakeet_engine import PARAKEET_MODEL_ID
    dialog, _ = _settings(dict(DEFAULT_CONFIG, language="en", local_model_size=PARAKEET_MODEL_ID),
                          installed=True, runtime=True, tmp_path=tmp_path)
    assert dialog.combo_model.currentText().startswith(PARAKEET_MODEL_ID)


def test_settings_explains_a_missing_runtime_instead_of_asking_for_the_model(qapp, tmp_path):
    from engine.config import DEFAULT_CONFIG
    from engine.parakeet_engine import PARAKEET_MODEL_ID
    dialog, available = _settings(dict(DEFAULT_CONFIG, language="en", local_model_size=PARAKEET_MODEL_ID),
                                  installed=True, runtime=False, tmp_path=tmp_path)
    dialog.combo_model.setCurrentIndex(dialog._parakeet_index())
    with patch("engine.parakeet_engine.runtime_available", return_value=False):
        warned = _save(dialog, available)
    assert warned.called and "runtime" in warned.call_args[0][2] and not dialog.saved


@pytest.mark.parametrize("model", ["tiny", "base", "small", "medium"])
def test_settings_opens_on_the_configured_whisper_model(qapp, tmp_path, model):
    from engine.config import DEFAULT_CONFIG
    dialog, _ = _settings(dict(DEFAULT_CONFIG, language="en", local_model_size=model),
                          installed=True, runtime=True, tmp_path=tmp_path)
    assert dialog.combo_model.currentText().split(" — ")[0] == model


def test_the_parakeet_download_is_pinned_and_verified():
    from engine import parakeet_engine as pe
    from engine.model_downloader import get_model_specs, get_target_model_dir
    (spec,) = get_model_specs(pe.PARAKEET_MODEL_ID)
    assert spec.url.startswith("https://huggingface.co/") and pe.MODEL_REVISION in spec.url
    assert spec.sha256 == pe.MODEL_SHA256 and spec.size == pe.MODEL_BYTES
    assert get_target_model_dir(pe.PARAKEET_MODEL_ID).name == pe.MODEL_DIR_NAME


if __name__ == "__main__":
    sys.exit(int(pytest.main([__file__, "-q"])))
