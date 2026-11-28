"""Keep microphone ready, recording-ready cue, standby format negotiation and Settings saves.

Covers the v3.2.3 close-out microphone behavior:
- the standby stream uses the same format fallback as recording (48 kHz-only endpoints);
- "ready" means audio frames arrived from the current stream, not just stream.start();
- the orchestrator announces Recording (and plays the start chime) only once audio flows;
- enabling Keep microphone ready reopens an already released microphone;
- unrelated Settings saves keep the legacy shortcut aliases and custom idle delays.
"""

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

_PROFILE = tempfile.mkdtemp(prefix="fp_keep_ready_")
os.environ["FLOWPILOT_CONFIG_DIR"] = _PROFILE
os.environ["FLOWPILOT_CONFIG_FILE"] = str(Path(_PROFILE) / "config.json")
os.environ["FLOWPILOT_MUTEX_NAME"] = f"FlowPilot_KeepReadyTest_{os.getpid()}"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

from engine import audio_recorder as recorder_mod  # noqa: E402
from engine.audio_recorder import AudioRecorder  # noqa: E402
from engine.orchestrator import AppState, FlowOrchestrator  # noqa: E402
from engine.session import DictationSession  # noqa: E402


class FakeStream:
    """PortAudio stand-in that refuses unsupported sample rates like a 48 kHz-only WASAPI endpoint."""

    opened = []

    def __init__(self, samplerate, channels, dtype, device, callback, supported=(48000,)):
        if samplerate not in supported:
            raise RuntimeError(f"Invalid sample rate {samplerate}")
        self.samplerate, self.channels, self.callback = samplerate, channels, callback
        self.active = False
        FakeStream.opened.append(self)

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def close(self):
        self.active = False

    def feed(self, frames=480):
        self.callback(np.zeros((frames, self.channels), dtype="float32"), frames, None, None)


def fake_sd(supported=(48000,)):
    return SimpleNamespace(
        InputStream=lambda **kw: FakeStream(**kw, supported=supported),
        query_devices=lambda device=None, kind=None: {"default_samplerate": 48000.0, "max_input_channels": 2},
    )


class RecorderReadinessTests(unittest.TestCase):
    def setUp(self):
        FakeStream.opened = []

    def test_standby_warmup_falls_back_to_native_rate_like_recording(self):
        rec = AudioRecorder(device=3)
        with patch.object(recorder_mod, "sd", fake_sd()):
            rec.warmup_stream()
        self.assertIsNotNone(rec.stream, "standby must open on a 48 kHz-only endpoint")
        self.assertEqual(rec.capture_sample_rate, 48000)
        self.assertEqual(rec.stream.samplerate, 48000)
        rec.stream.feed()
        self.assertTrue(rec.is_audio_flowing())
        rec.close()

    def test_ready_requires_frames_from_the_current_stream(self):
        rec = AudioRecorder(device=3)
        with patch.object(recorder_mod, "sd", fake_sd(supported=(16000, 48000))):
            rec.warmup_stream()
            first = rec.stream
            self.assertTrue(first.active)
            self.assertFalse(rec.is_audio_flowing(), "an opened but silent stream is not ready")
            self.assertFalse(rec.wait_for_audio(0.05))
            first.feed()
            self.assertTrue(rec.wait_for_audio(0.05))
            rec.release_idle_stream()
            self.assertFalse(rec.is_audio_flowing())
            rec.warmup_stream()
            second = rec.stream
            self.assertIsNot(first, second)
            first.feed()  # a late callback from the released stream
            self.assertFalse(rec.is_audio_flowing(), "a stale stream's callback must not mark the new one ready")
            second.feed()
            self.assertTrue(rec.is_audio_flowing())
        rec.close()

    def test_late_callback_from_closed_stream_after_current_frames_changes_nothing(self):
        rec = AudioRecorder(device=3)
        with patch.object(recorder_mod, "sd", fake_sd(supported=(16000,))):
            rec.warmup_stream()
            old = rec.stream
            old.feed()
            rec.release_idle_stream()
            rec.warmup_stream()
            current = rec.stream
            current.callback(np.full((480, 1), 0.25, dtype="float32"), 480, None, None)
            self.assertTrue(rec.is_audio_flowing())
            seen_at = rec._last_callback_at
            # The closed predecessor delivers one more buffer after the current stream's frame.
            old.callback(np.full((480, 1), 0.9, dtype="float32"), 480, None, "input overflow")
            self.assertTrue(rec.is_audio_flowing(), "a late callback must not unset readiness")
            self.assertEqual(len(rec._preroll_buffer), 1)
            self.assertTrue(np.all(rec._preroll_buffer[0] == 0.25), "the predecessor's PCM must not enter the pre-roll")
            self.assertEqual(rec._last_callback_at, seen_at, "a stale callback must not refresh stall detection")
            self.assertIsNone(rec._capture_error)

            rec.start_recording()
            old.callback(np.full((480, 1), 0.9, dtype="float32"), 480, None, "input overflow")
            self.assertIsNone(rec._capture_error, "a stale callback must not fail the new recording")
            self.assertFalse(any(np.any(frame == 0.9) for frame in rec.audio_frames))
            current.callback(np.full((480, 1), 0.5, dtype="float32"), 480, None, None)
            self.assertTrue(any(np.all(frame == 0.5) for frame in rec.audio_frames))
        rec.close()

    def test_callback_after_release_without_replacement_is_ignored(self):
        rec = AudioRecorder(device=3)
        with patch.object(recorder_mod, "sd", fake_sd(supported=(16000,))):
            rec.warmup_stream()
            stream = rec.stream
            rec.release_idle_stream()
            stream.callback(np.full((480, 1), 0.9, dtype="float32"), 480, None, None)
            self.assertEqual(len(rec._preroll_buffer), 0, "a released stream must not refill the pre-roll")
            self.assertEqual(rec._last_callback_at, 0.0)
        rec.close()

    def test_first_frame_with_capture_error_is_not_ready(self):
        rec = AudioRecorder(device=3)
        with patch.object(recorder_mod, "sd", fake_sd(supported=(16000,))):
            rec.start_recording()  # cold start: the stream opens inside the recording
            rec.stream.callback(np.zeros((480, 1), dtype="float32"), 480, None, "input overflow")
            self.assertFalse(rec.is_audio_flowing(), "Recording must not be announced over a failing capture")
            self.assertFalse(rec.wait_for_audio(0.05))
            self.assertIn("lost audio", rec.capture_health_error())
        rec.close()

    def test_wait_for_audio_stops_when_aborted(self):
        rec = AudioRecorder(device=3)
        with patch.object(recorder_mod, "sd", fake_sd(supported=(16000,))):
            rec.warmup_stream()
            t0 = time.monotonic()
            self.assertFalse(rec.wait_for_audio(2.0, should_abort=lambda: True))
            self.assertLess(time.monotonic() - t0, 0.5)
        rec.close()


def build_orchestrator(events, recorder):
    orch = FlowOrchestrator.__new__(FlowOrchestrator)
    orch._state_lock = threading.RLock()
    orch._mic_release_lock = threading.RLock()
    orch._capture_watchdog_stop = threading.Event()
    orch._stopped = False
    orch._stop_pending = False
    orch.is_processing = False
    orch._current_session = None
    orch._auto_stop_timer = None
    orch._idle_unload_timer = None
    orch._idle_mic_timer = None
    orch._idle_unload_timeout_sec = 600.0
    orch._idle_mic_backoff_sec = 60.0
    orch._idle_mic_generation = 0
    orch._device_selection = {"mode": "default"}
    orch._last_device_resolution = SimpleNamespace(device_index=None, device_info=None, error_message=None)
    orch._auxiliary_hotkeys = {}
    orch.state = AppState.IDLE
    orch.config = {"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle", "smart_pause_during_calls": False,
                   "active_tone_mode": "general", "idle_mic_backoff_sec": 60.0,
                   "audio_input_selection": {"mode": "default"}}
    orch.capture_monitor = None
    orch.target_window_info = {"process_name": "test"}
    orch.feedback = SimpleNamespace(enabled=False, play_start=lambda: events.append("play_start"),
                                    play_error=lambda: events.append("play_error"))
    orch.ducker = SimpleNamespace(start_ducking=lambda: None, stop_ducking=lambda: None)
    orch._notify = lambda state, extra=None: events.append(("notify", state))
    orch._start_capture_watchdog = lambda session: events.append("watchdog")
    orch.recorder = recorder
    return orch


class ControlledRecorder:
    def __init__(self, events, flows_after=0.0, healthy=True):
        self.events = events
        self.flows_after = flows_after
        self.healthy = healthy
        self.device = None
        self._device_change_pending = False
        self.started_at = None
        self.is_recording = False

    def has_healthy_hot_stream(self):
        return self.healthy

    def set_device(self, dev, defer_if_recording=False, warmup=True):
        self.device = dev

    def start_recording(self):
        self.events.append("recorder_start")
        self.started_at = time.monotonic()
        self.is_recording = True

    def is_audio_flowing(self):
        return self.started_at is not None and self.flows_after is not None and \
            time.monotonic() - self.started_at >= self.flows_after

    def wait_for_audio(self, timeout, should_abort=None):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.is_audio_flowing():
                self.events.append("audio_flowing")
                return True
            if should_abort and should_abort():
                return False
            time.sleep(0.005)
        return False

    def warmup_stream(self):
        self.events.append("warmup")
        self.started_at = time.monotonic()

    def stop_recording(self, *a, **k):
        self.events.append("recorder_stop")
        self.is_recording = False

    def close(self):
        self.events.append("recorder_close")

    def release_idle_stream(self):
        self.events.append("release")
        return True


def run_start_worker(orch):
    captured = {}
    real_thread = threading.Thread

    def capture_thread(*args, **kwargs):
        if kwargs.get("name") == "FlowPilot-MicStarter":
            captured["t"] = real_thread(target=kwargs["target"], args=kwargs.get("args", ()), daemon=True)
            return captured["t"]
        return real_thread(*args, **kwargs)

    with patch("engine.orchestrator.WindowInspector.get_active_window_info", return_value={"process_name": "test"}), \
         patch("engine.orchestrator.resolve_audio_input",
               return_value=SimpleNamespace(device_index=None, device_info=None, error_message=None)), \
         patch("engine.orchestrator.refresh_audio_devices", return_value=True), \
         patch("engine.orchestrator.threading.Thread", side_effect=capture_thread):
        orch.start_dictation()
    captured["t"].join(timeout=5.0)


class ReadyCueTests(unittest.TestCase):
    def test_recording_is_announced_only_after_audio_flows(self):
        events = []
        orch = build_orchestrator(events, ControlledRecorder(events, flows_after=0.15, healthy=False))
        run_start_worker(orch)
        order = [e for e in events if e in ("recorder_start", "audio_flowing", "play_start")
                 or e == ("notify", AppState.RECORDING)]
        self.assertEqual(order, ["recorder_start", "audio_flowing", "play_start", ("notify", AppState.RECORDING)])
        self.assertEqual(orch.state, AppState.RECORDING)

    def test_silent_microphone_reports_error_instead_of_recording(self):
        events = []
        recorder = ControlledRecorder(events, flows_after=None, healthy=False)
        orch = build_orchestrator(events, recorder)
        with patch.object(FlowOrchestrator, "CAPTURE_READY_TIMEOUT_SEC", 0.2, create=True), \
             patch("engine.orchestrator.time.sleep"):
            run_start_worker(orch)
        self.assertNotIn(("notify", AppState.RECORDING), events)
        self.assertNotIn("play_start", events)
        self.assertIn(("notify", AppState.ERROR), events)
        self.assertIn("recorder_stop", events)
        self.assertFalse(recorder.is_recording)

    def test_capture_error_on_first_frames_is_reported_as_that_error(self):
        events, messages = [], []
        recorder = ControlledRecorder(events, flows_after=None, healthy=False)
        recorder.opening_error = lambda: "Microphone capture lost audio (input overflow). Reconnect it and retry."
        orch = build_orchestrator(events, recorder)
        orch._notify = lambda state, extra=None: (events.append(("notify", state)),
                                                  messages.append((extra or {}).get("message")))
        with patch.object(FlowOrchestrator, "CAPTURE_READY_TIMEOUT_SEC", 0.2, create=True), \
             patch("engine.orchestrator.time.sleep"):
            run_start_worker(orch)
        self.assertNotIn(("notify", AppState.RECORDING), events)
        self.assertIn(("notify", AppState.ERROR), events)
        self.assertTrue(any(m and "lost audio" in m for m in messages), messages)

    def test_cancel_while_microphone_opens_never_announces_recording(self):
        events = []
        recorder = ControlledRecorder(events, flows_after=None, healthy=False)
        orch = build_orchestrator(events, recorder)
        original_start = recorder.start_recording

        def start_then_cancel():
            original_start()
            orch._current_session.cancel("user_cancelled")
        recorder.start_recording = start_then_cancel
        run_start_worker(orch)
        self.assertNotIn(("notify", AppState.RECORDING), events)
        self.assertNotIn("play_start", events)


class KeepReadyTests(unittest.TestCase):
    def _wait_for(self, events, item, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if item in events:
                return True
            time.sleep(0.01)
        return False

    def test_zero_delay_reopens_a_released_microphone_when_idle(self):
        events = []
        recorder = ControlledRecorder(events, flows_after=0.0, healthy=False)
        orch = build_orchestrator(events, recorder)
        orch._idle_mic_backoff_sec = 0.0
        orch._schedule_idle_mic_backoff()
        self.assertTrue(self._wait_for(events, "warmup"), "keep-ready must reopen a closed microphone")
        self.assertIsNone(orch._idle_mic_timer)

    def test_positive_delay_does_not_reopen(self):
        events = []
        orch = build_orchestrator(events, ControlledRecorder(events, healthy=False))
        orch._idle_mic_backoff_sec = 60.0
        orch._schedule_idle_mic_backoff()
        time.sleep(0.2)
        self.assertNotIn("warmup", events)
        orch._cancel_idle_mic_backoff()

    def test_keep_ready_does_not_reopen_while_busy_or_stopped(self):
        for state, stopped in ((AppState.RECORDING, False), (AppState.IDLE, True)):
            events = []
            orch = build_orchestrator(events, ControlledRecorder(events, healthy=False))
            orch._idle_mic_backoff_sec = 0.0
            orch.state = state
            orch._stopped = stopped
            orch._ensure_standby_stream()
            self.assertNotIn("warmup", events, f"state={state} stopped={stopped}")

    def test_update_config_to_zero_reopens_released_microphone(self):
        events = []
        recorder = ControlledRecorder(events, healthy=False)
        orch = build_orchestrator(events, recorder)
        orch.stt = SimpleNamespace(config=None)
        orch.processor = SimpleNamespace(config=None)
        orch.hotkey_service = SimpleNamespace(is_alive=lambda: True)
        res = SimpleNamespace(device_index=None, device_info=None, error_message=None)
        with patch("engine.orchestrator.save_config", return_value=True), \
             patch("engine.orchestrator.resolve_audio_input", return_value=res):
            self.assertTrue(orch.update_config({"idle_mic_backoff_sec": 0}))
        self.assertTrue(self._wait_for(events, "warmup"))
        self.assertEqual(orch.config["idle_mic_backoff_sec"], 0)

    def test_restart_with_zero_keeps_microphone_without_release_timer(self):
        events = []
        orch = build_orchestrator(events, ControlledRecorder(events, healthy=True))
        orch._idle_mic_backoff_sec = 0.0
        orch._schedule_idle_mic_backoff()
        time.sleep(0.2)
        self.assertIsNone(orch._idle_mic_timer)
        self.assertNotIn("release", events)


class OpeningCueResponsivenessTests(unittest.TestCase):
    """A slow standby open must never hold up the shortcut or a Settings save."""

    def _slow_standby(self, events):
        gate = threading.Event()
        recorder = ControlledRecorder(events, flows_after=0.0, healthy=False)

        def slow_warmup():
            events.append("warmup_begin")
            gate.wait(5.0)
            recorder.started_at = time.monotonic()
            recorder.healthy = True
            events.append("warmup_end")
        recorder.warmup_stream = slow_warmup
        orch = build_orchestrator(events, recorder)
        orch._idle_mic_backoff_sec = 0.0
        standby = threading.Thread(target=orch._ensure_standby_stream, daemon=True)
        standby.start()
        deadline = time.monotonic() + 2.0
        while "warmup_begin" not in events and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertIn("warmup_begin", events)
        return orch, recorder, gate, standby

    def test_press_and_release_while_standby_opens_are_not_blocked(self):
        events = []
        orch, recorder, gate, standby = self._slow_standby(events)
        workers, real_thread = [], threading.Thread

        def capture_thread(*args, **kwargs):
            thread = real_thread(*args, **kwargs)
            if kwargs.get("name") == "FlowPilot-MicStarter":
                workers.append(thread)
            return thread

        queued_stops = []
        with patch("engine.orchestrator.WindowInspector.get_active_window_info", return_value={"process_name": "test"}), \
             patch("engine.orchestrator.resolve_audio_input",
                   return_value=SimpleNamespace(device_index=None, device_info=None, error_message=None)), \
             patch("engine.orchestrator.refresh_audio_devices", return_value=True), \
             patch("engine.orchestrator.threading.Thread", side_effect=capture_thread):
            press = real_thread(target=orch.start_dictation, daemon=True)
            t0 = time.monotonic()
            press.start()
            press.join(1.0)
            press_ms = 1000 * (time.monotonic() - t0)
            self.assertFalse(press.is_alive(), "the shortcut press waited for the microphone driver")
            self.assertLess(press_ms, 500)
            self.assertEqual(orch.state, AppState.STARTING_RECORDING)
            self.assertIn(("notify", AppState.STARTING_RECORDING), events, "Opening cue must show at once")
            self.assertNotIn("recorder_start", events)

            orch.stop_dictation_and_process()  # push-to-talk release while the driver is still opening
            self.assertTrue(orch._stop_pending)
            orch.stop_dictation_and_process = lambda is_silence_stop=False: queued_stops.append(is_silence_stop)

            gate.set()
            standby.join(3.0)
            for worker in workers:
                worker.join(3.0)
        self.assertLess(events.index("warmup_end"), events.index("recorder_start"),
                        "the recording starts on the stream the standby open produced")
        self.assertEqual(queued_stops, [True], "the queued release stops the recording exactly once")
        self.assertNotIn("play_start", events)

    def test_settings_save_is_not_blocked_by_a_slow_standby_open(self):
        events = []
        orch, recorder, gate, standby = self._slow_standby(events)
        orch.stt = SimpleNamespace(config=None)
        orch.processor = SimpleNamespace(config=None)
        orch.hotkey_service = SimpleNamespace(is_alive=lambda: True)
        res = SimpleNamespace(device_index=7, device_info={"name": "USB mic"}, error_message=None)
        with patch("engine.orchestrator.save_config", return_value=True), \
             patch("engine.orchestrator.resolve_audio_input", return_value=res):
            t0 = time.monotonic()
            applied = orch.update_config({"audio_input_selection": {"mode": "endpoint", "name": "USB mic"}})
            save_ms = 1000 * (time.monotonic() - t0)
        self.assertTrue(applied)
        self.assertLess(save_ms, 500, "Settings save waited for the microphone driver")
        gate.set()
        standby.join(3.0)
        deadline = time.monotonic() + 3.0
        while recorder.device != 7 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(recorder.device, 7, "the new microphone is applied once the driver is free")


class MiniHotkeyService:
    def __init__(self, blocked=()):
        self.blocked, self.keys, self.alive, self.started = set(blocked), [], False, False
        self.stats = {"errors": []}

    def is_alive(self):
        return self.alive

    def register(self, key, callback, on_release=None, suppress=True):
        self.keys.append(key)
        return len(self.keys)

    def start(self, timeout=3.0):
        self.started = self.alive = True
        return True

    def is_registered(self, hk_id):
        return self.started and self.keys[hk_id - 1] not in self.blocked

    def failed_hotkeys(self):
        return [k for k in self.keys if k in self.blocked]

    def stop(self):
        self.alive = False


class MixedSaveTests(unittest.TestCase):
    def test_mixed_save_keeps_microphone_choice_and_restores_shortcut(self):
        events, notices, saved = [], [], []
        recorder = ControlledRecorder(events, healthy=False)
        orch = build_orchestrator(events, recorder)
        orch.config.update({"hotkey": "F9", "hotkey_exclusive": True, "hotkey_mode": "toggle"})
        orch.stt = SimpleNamespace(config=None)
        orch.processor = SimpleNamespace(config=None)
        orch._mute_hotkey_registered = False
        orch.on_notice = notices.append
        orch.hotkey_service = MiniHotkeyService()
        orch.start_hotkey_listener()
        res = SimpleNamespace(device_index=None, device_info=None, error_message=None)
        with patch("engine.orchestrator.save_config", side_effect=lambda c: saved.append(dict(c)) or True), \
             patch("engine.orchestrator.resolve_audio_input", return_value=res), \
             patch("engine.hotkey_service.get_hotkey_service",
                   side_effect=[MiniHotkeyService(blocked={"Ctrl+F10"}), MiniHotkeyService()]), \
             patch("engine.hotkey_service.Win32HotkeyService.test_hotkey_availability",
                   return_value=(True, "Available")):
            applied = orch.update_config({"hotkey": "Ctrl+F10", "idle_mic_backoff_sec": 0})
        self.assertFalse(applied)
        self.assertEqual(orch.config["hotkey"], "F9")
        self.assertEqual(orch.config["idle_mic_backoff_sec"], 0)
        self.assertEqual(saved[-1]["hotkey"], "F9")
        self.assertEqual(saved[-1]["idle_mic_backoff_sec"], 0, "disk must match what FlowPilot applied")
        self.assertTrue(any("Ctrl+F10" in n["message"] for n in notices))
        deadline = time.monotonic() + 2.0
        while "warmup" not in events and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertIn("warmup", events, "the applied keep-ready choice must reopen the microphone")


class ShortcutPreservationTests(unittest.TestCase):
    def test_same_shortcut_in_another_spelling_is_not_a_change(self):
        events = []
        orch = build_orchestrator(events, ControlledRecorder(events))
        orch.config.update({"hotkey": "<ctrl>+<shift>+<space>", "hotkey_exclusive": False})
        orch.stt = SimpleNamespace(config=None)
        orch.processor = SimpleNamespace(config=None)
        restarted = []
        orch.stop_hotkey_listener = lambda: restarted.append("stop")
        orch.hotkey_service = SimpleNamespace(is_alive=lambda: True)
        res = SimpleNamespace(device_index=None, device_info=None, error_message=None)
        with patch("engine.orchestrator.save_config", return_value=True), \
             patch("engine.orchestrator.resolve_audio_input", return_value=res):
            self.assertTrue(orch.update_config({"hotkey": "Ctrl+Shift+Space", "idle_mic_backoff_sec": 0}))
        self.assertFalse(orch.config["hotkey_exclusive"], "F9 and Ctrl+Alt+Space aliases must stay")
        self.assertEqual(restarted, [], "an unchanged shortcut must not re-register")


def _make_dialog(config, on_save):
    from PySide6.QtWidgets import QApplication
    from engine.personalization import PersonalizationEngine
    from ui.settings_dialog import SettingsDialog
    QApplication.instance() or QApplication(sys.argv)
    return SettingsDialog(config=config, on_save=on_save,
                          personalization=PersonalizationEngine(storage_path=Path(_PROFILE) / "pz.json"))


class SettingsSaveTests(unittest.TestCase):
    BASE = {"local_model_size": "base", "language": "en", "active_tone_mode": "general",
            "hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle", "hotkey_exclusive": False,
            "audio_input_selection": {"mode": "default"}, "history": []}

    def _save(self, dialog):
        from PySide6.QtWidgets import QMessageBox
        with patch.object(dialog, "_test_current_hotkey", return_value=True), \
             patch.object(QMessageBox, "information"), patch.object(QMessageBox, "warning") as warn:
            dialog._save_settings()
        return warn

    def test_unrelated_save_keeps_aliases_and_custom_delay(self):
        saved = {}
        dialog = _make_dialog({**self.BASE, "idle_mic_backoff_sec": 120.0}, lambda c: saved.update(c))
        self.assertFalse(dialog.chk_keep_mic_ready.isChecked())
        dialog.chk_sound.setChecked(not dialog.chk_sound.isChecked())
        self._save(dialog)
        self.assertFalse(saved["hotkey_exclusive"])
        self.assertEqual(saved["idle_mic_backoff_sec"], 120.0)

    def test_changing_the_shortcut_still_drops_legacy_aliases(self):
        saved = {}
        dialog = _make_dialog(dict(self.BASE), lambda c: saved.update(c))
        dialog.combo_shortcut.setEditText("Ctrl+F10")
        self._save(dialog)
        self.assertTrue(saved["hotkey_exclusive"])

    def test_keep_ready_switch_maps_to_zero_and_back(self):
        saved = {}
        dialog = _make_dialog({**self.BASE, "idle_mic_backoff_sec": 90.0}, lambda c: saved.update(c))
        dialog.chk_keep_mic_ready.setChecked(True)
        self._save(dialog)
        self.assertEqual(saved["idle_mic_backoff_sec"], 0.0)

        reopened = _make_dialog({**self.BASE, "idle_mic_backoff_sec": 0.0}, lambda c: saved.update(c))
        self.assertTrue(reopened.chk_keep_mic_ready.isChecked())
        reopened.chk_keep_mic_ready.setChecked(False)
        self._save(reopened)
        self.assertEqual(saved["idle_mic_backoff_sec"], 60.0)

    def test_switch_explains_the_tradeoff(self):
        dialog = _make_dialog(dict(self.BASE), lambda c: None)
        text = dialog.lbl_keep_mic_ready.text().lower()
        for phrase in ("microphone", "in use", "bluetooth", "quit"):
            self.assertIn(phrase, text)

    def test_partial_failure_reports_what_applied_and_resets_shortcut_controls(self):
        from engine.config import save_config
        persisted = {**self.BASE, "idle_mic_backoff_sec": 0.0}
        save_config(persisted)  # what the orchestrator kept: old shortcut, new keep-ready choice

        dialog = _make_dialog(dict(self.BASE), lambda c: False)
        dialog.chk_keep_mic_ready.setChecked(True)
        dialog.combo_shortcut.setEditText("Ctrl+F10")
        warn = self._save(dialog)
        message = warn.call_args.args[2]
        self.assertIn("Ctrl+F10", message)
        self.assertIn("Ctrl+Shift+Space", message)
        self.assertIn("other changes were saved", message.lower())
        self.assertEqual(dialog.combo_shortcut.currentText(), "Ctrl+Shift+Space")
        self.assertTrue(dialog.chk_keep_mic_ready.isChecked())


class HudCueTests(unittest.TestCase):
    def test_hud_names_opening_and_recording_states(self):
        from PySide6.QtWidgets import QApplication
        from ui.floating_hud import FloatingHUD
        QApplication.instance() or QApplication(sys.argv)
        hud = FloatingHUD()
        hud.update_state("starting", {})
        self.assertIn("Opening microphone", hud.windowTitle())
        self.assertIn("Recording appears", hud.toolTip())
        hud.update_state("listening", {})
        self.assertEqual(hud.windowTitle(), "FlowPilot: Recording")
        self.assertEqual(hud.accessibleName(), "FlowPilot: Recording")
        hud.update_state("processing", {})
        self.assertNotIn("Recording", hud.windowTitle())
        hud.close()

    def _hud(self):
        from PySide6.QtWidgets import QApplication
        from ui.floating_hud import FloatingHUD
        QApplication.instance() or QApplication(sys.argv)
        hud = FloatingHUD()
        self.addCleanup(hud.close)
        return hud

    def test_visible_badge_says_opening_then_recording_then_clears(self):
        from ui.floating_hud import OPENING_BADGE, RECORDING_BADGE
        hud = self._hud()
        hud.update_state("starting", {})
        self.assertEqual(hud._toast_message, OPENING_BADGE)
        hud.update_state("listening", {})
        self.assertEqual(hud._toast_message, RECORDING_BADGE)
        hud.update_state("listening", {"is_muted": False})  # repeated state keeps the badge timer
        self.assertEqual(hud._toast_message, RECORDING_BADGE)
        hud.update_state("processing", {})
        self.assertIsNone(hud._toast_message, "a short dictation must not keep saying Recording")

    def test_cancel_while_opening_clears_the_badge(self):
        hud = self._hud()
        hud.update_state("starting", {})
        hud.update_state("cancelled", {})
        self.assertIsNone(hud._toast_message)

    def test_recovery_toast_is_shown_and_not_cleared_by_the_badge(self):
        # Regression: _toast_timer was never initialised, so the first toast raised
        # AttributeError and left the HUD (and tray) stuck in the previous state.
        hud = self._hud()
        hud.update_state("listening", {})
        hud.update_state("error", {"injection_status": "FAILED_RECOVERY_AVAILABLE"})
        self.assertEqual(hud._current_state, "error")
        self.assertIn("recovery", hud._toast_message.lower())

    def test_edge_presentation_draws_no_badge(self):
        hud = self._hud()
        hud.set_presentation("edge")
        hud.update_state("starting", {})
        hud.update_state("listening", {})
        self.assertIsNone(hud._toast_message)

    def test_badges_fit_the_narrowest_normal_hud(self):
        from PySide6.QtGui import QFont, QFontDatabase, QFontInfo, QFontMetrics
        from ui.companion_renderer import CompanionRenderer
        from ui.floating_hud import OPENING_BADGE, RECORDING_BADGE
        self._hud()  # ensures a QApplication for font metrics
        font = QFont("Segoe UI", 8, QFont.Bold)  # the toast font
        if QFontInfo(font).family() != "Segoe UI":
            # The offscreen platform lacks the system font list; load the real file.
            bold = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "segoeuib.ttf"
            if not bold.exists() or QFontDatabase.addApplicationFont(str(bold)) < 0:
                self.skipTest("Segoe UI Bold is unavailable, so the badge width can't be measured")
            font = QFont("Segoe UI", 8, QFont.Bold)
        width = min(CompanionRenderer.get_preferred_size(s)[0]
                    for s in ("signal", "wave_bar", "mascot", "pilot", "kitty"))
        metrics = QFontMetrics(font)
        for badge in (OPENING_BADGE, RECORDING_BADGE):
            self.assertLessEqual(metrics.horizontalAdvance(badge), width - 4, badge)


if __name__ == "__main__":
    result = unittest.main(exit=False, verbosity=2)
    sys.exit(0 if result.result.wasSuccessful() else 1)
