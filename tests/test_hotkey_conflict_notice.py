"""Shortcut conflicts raise an error only when dictation has no working shortcut.

A blocked auxiliary or legacy alias shortcut produces one warning naming the blocked
keys; it must not put the HUD or tray into the error state.
"""

import ctypes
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

_PROFILE = tempfile.mkdtemp(prefix="fp_hotkey_notice_")
os.environ["FLOWPILOT_CONFIG_DIR"] = _PROFILE
os.environ["FLOWPILOT_CONFIG_FILE"] = str(Path(_PROFILE) / "config.json")
os.environ["FLOWPILOT_MUTEX_NAME"] = f"FlowPilot_HotkeyNoticeTest_{os.getpid()}"
os.environ.setdefault("FLOWPILOT_NO_POPUP", "1")

from engine.orchestrator import FlowOrchestrator, AppState  # noqa: E402


class FakeService:
    """Hotkey service double that reports per-shortcut registration results."""

    def __init__(self, blocked=(), start_result=True):
        self.blocked = set(blocked)
        self.start_result = start_result
        self.keys = []
        self._ids = {}
        self.alive = False
        self.started = False
        self.stats = {"errors": []}

    def is_alive(self):
        return self.alive

    def register(self, key, callback, on_release=None, suppress=True):
        self.keys.append(key)
        hk_id = len(self.keys)
        self._ids[hk_id] = key
        return hk_id

    def start(self, timeout=3.0):
        self.started = True
        if self.start_result is False:
            return False
        self.alive = True
        for hk_id, key in self._ids.items():
            if key in self.blocked:
                self.stats["errors"].append(f"Failed to register hotkey #{hk_id} '{key}' (Win32 Error: 1409)")
        return self.start_result

    def is_registered(self, hk_id):
        return self.started and self.start_result is not False and self._ids.get(hk_id) not in self.blocked

    def failed_hotkeys(self):
        if self.start_result is False:
            return list(self._ids.values())
        return [k for k in self._ids.values() if k in self.blocked]

    def stop(self):
        self.alive = False


class LegacyFakeService(FakeService):
    """Older double without per-shortcut accessors, as used by existing suites."""

    is_registered = None
    failed_hotkeys = None

    def __getattribute__(self, name):
        if name in ("is_registered", "failed_hotkeys"):
            raise AttributeError(name)
        return super().__getattribute__(name)


def make_orchestrator(config, service):
    orch = FlowOrchestrator.__new__(FlowOrchestrator)
    orch.config = dict(config)
    orch.hotkey_service = service
    orch._auxiliary_hotkeys = {}
    orch._mute_hotkey_registered = False
    orch.payloads = []
    orch.notices = []
    orch.on_state_change = orch.payloads.append
    orch.on_notice = orch.notices.append
    return orch


def errors(orch):
    return [p for p in orch.payloads if p.get("app_state") == AppState.ERROR]


class HotkeyConflictNoticeTests(unittest.TestCase):
    def test_all_shortcuts_registered_is_silent(self):
        orch = make_orchestrator({"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle"}, FakeService())
        orch.start_hotkey_listener()
        self.assertEqual(errors(orch), [])
        self.assertEqual(orch.notices, [])

    def test_extra_shortcuts_blocked_warns_without_error(self):
        orch = make_orchestrator(
            {"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle"},
            FakeService(blocked={"F9", "Alt+Shift+Z"}),
        )
        orch.start_hotkey_listener()
        self.assertEqual(errors(orch), [], "a working dictation shortcut must not raise an error")
        self.assertEqual(len(orch.notices), 1)
        notice = orch.notices[0]
        self.assertEqual(notice.get("level"), "warning")
        self.assertIn("Ctrl+Shift+Space", notice["message"])
        self.assertIn("F9", notice["message"])
        self.assertIn("Alt+Shift+Z", notice["message"])
        self.assertEqual(notice.get("blocked"), ["F9", "Alt+Shift+Z"])

    def test_chosen_shortcut_blocked_but_alias_works_is_error_naming_alias(self):
        orch = make_orchestrator(
            {"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle", "hotkey_exclusive": False},
            FakeService(blocked={"Ctrl+Shift+Space"}),
        )
        orch.start_hotkey_listener()
        errs = errors(orch)
        self.assertEqual(len(errs), 1)
        self.assertIn("Ctrl+Shift+Space", errs[0]["message"])
        self.assertIn("F9", errs[0]["message"])
        self.assertIn("Settings", errs[0]["message"])
        self.assertEqual(orch.notices, [])

    def test_push_to_talk_alias_counts_as_working_dictation(self):
        orch = make_orchestrator(
            {"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "push_to_talk", "hotkey_exclusive": False},
            FakeService(blocked={"Ctrl+Shift+Space", "Ctrl+Alt+Space"}),
        )
        orch.start_hotkey_listener()
        errs = errors(orch)
        self.assertEqual(len(errs), 1)
        self.assertIn("F9", errs[0]["message"])
        self.assertNotIn("no working shortcut", errs[0]["message"].lower())

    def test_exclusive_shortcut_blocked_means_no_working_shortcut(self):
        orch = make_orchestrator(
            {"hotkey": "F9", "hotkey_mode": "push_to_talk", "hotkey_exclusive": True},
            FakeService(blocked={"F9", "Alt+Shift+Z"}),
        )
        orch.start_hotkey_listener()
        errs = errors(orch)
        self.assertEqual(len(errs), 1)
        self.assertIn("no working shortcut", errs[0]["message"].lower())
        self.assertIn("F9", errs[0]["message"])
        self.assertIn("Settings", errs[0]["message"])
        self.assertEqual(orch.notices, [])

    def test_chosen_shortcut_and_all_aliases_blocked_means_no_working_shortcut(self):
        orch = make_orchestrator(
            {"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle", "hotkey_exclusive": False},
            FakeService(blocked={"Ctrl+Shift+Space", "F9", "Ctrl+Alt+Space"}),
        )
        orch.start_hotkey_listener()
        errs = errors(orch)
        self.assertEqual(len(errs), 1)
        self.assertIn("no working shortcut", errs[0]["message"].lower())

    def test_service_start_failure_with_no_errors_is_reported(self):
        orch = make_orchestrator(
            {"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle"},
            FakeService(start_result=False),
        )
        orch.start_hotkey_listener()
        errs = errors(orch)
        self.assertEqual(len(errs), 1, "a service that never started must not fail silently")
        self.assertIn("no working shortcut", errs[0]["message"].lower())

    def test_legacy_service_without_accessors_stays_quiet_when_clean(self):
        orch = make_orchestrator({"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle"}, LegacyFakeService())
        orch.start_hotkey_listener()
        self.assertEqual(errors(orch), [])
        self.assertEqual(orch.notices, [])

    def test_shortcut_change_reports_once_for_the_new_registration(self):
        first = FakeService()
        orch = make_orchestrator({"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle"}, first)
        orch.start_hotkey_listener()
        self.assertEqual(orch.notices, [])
        orch.stt = SimpleNamespace(config=None)
        orch.processor = SimpleNamespace(config=None)
        orch.recorder = SimpleNamespace(device=None, set_device=MagicMock())
        # Choosing a shortcut sets hotkey_exclusive, so F9 is no longer registered;
        # block an auxiliary shortcut that is still registered instead.
        replacement = FakeService(blocked={"Alt+Shift+Z"})
        with patch("engine.orchestrator.save_config", return_value=True), \
             patch("engine.hotkey_service.get_hotkey_service", return_value=replacement), \
             patch("engine.hotkey_service.Win32HotkeyService.test_hotkey_availability",
                   return_value=(True, "Available")):
            self.assertTrue(orch.update_config({"hotkey": "Ctrl+F10"}))
        self.assertEqual(errors(orch), [])
        self.assertEqual(len(orch.notices), 1)
        self.assertIn("Alt+Shift+Z", orch.notices[0]["message"])
        self.assertIn("Ctrl+F10", orch.notices[0]["message"])
        self.assertNotIn("F9", replacement.keys)

    def _prepare_update(self, orch):
        orch.stt = SimpleNamespace(config=None)
        orch.processor = SimpleNamespace(config=None)
        orch.recorder = SimpleNamespace(device=None, set_device=MagicMock())

    def _change(self, orch, new_config, services):
        saved = []
        with patch("engine.orchestrator.save_config", side_effect=lambda cfg: saved.append(dict(cfg)) or True), \
             patch("engine.hotkey_service.get_hotkey_service", side_effect=services), \
             patch("engine.hotkey_service.Win32HotkeyService.test_hotkey_availability",
                   return_value=(True, "Available")):
            applied = orch.update_config(new_config)
        return applied, saved

    def test_failed_replacement_keeps_previous_working_shortcut(self):
        original = FakeService()
        orch = make_orchestrator({"hotkey": "F9", "hotkey_mode": "push_to_talk", "hotkey_exclusive": True}, original)
        orch.start_hotkey_listener()
        self._prepare_update(orch)
        replacement = FakeService(blocked={"Ctrl+F10"})
        restored = FakeService()
        applied, saved = self._change(orch, {"hotkey": "Ctrl+F10"}, [replacement, restored])
        self.assertFalse(applied, "a shortcut that could not be registered must not be reported as applied")
        self.assertEqual(orch.config["hotkey"], "F9")
        self.assertEqual(saved[-1]["hotkey"], "F9", "the rollback must be persisted, not only kept in memory")
        self.assertIs(orch.hotkey_service, restored)
        self.assertTrue(restored.alive)
        self.assertFalse(replacement.alive)
        self.assertEqual(restored.keys[0], "F9")
        self.assertEqual(errors(orch), [], "the previous shortcut still works, so this is not an error")
        self.assertEqual(len(orch.notices), 1)
        message = orch.notices[0]["message"]
        self.assertIn("Ctrl+F10", message)
        self.assertIn("F9", message)
        self.assertIn("still works", message)

    def test_failed_mode_change_keeps_previous_mode(self):
        orch = make_orchestrator({"hotkey": "F9", "hotkey_mode": "toggle", "hotkey_exclusive": True}, FakeService())
        orch.start_hotkey_listener()
        self._prepare_update(orch)
        applied, saved = self._change(orch, {"hotkey_mode": "push_to_talk"},
                                      [FakeService(blocked={"F9"}), FakeService()])
        self.assertFalse(applied)
        self.assertEqual(orch.config["hotkey_mode"], "toggle")
        self.assertEqual(errors(orch), [])

    def test_no_rollback_when_previous_shortcut_was_not_working(self):
        orch = make_orchestrator({"hotkey": "F9", "hotkey_mode": "toggle", "hotkey_exclusive": True},
                                 FakeService(blocked={"F9"}))
        orch.start_hotkey_listener()
        orch.payloads.clear()
        self._prepare_update(orch)
        replacement = FakeService(blocked={"Ctrl+F10"})
        applied, _ = self._change(orch, {"hotkey": "Ctrl+F10"}, [replacement])
        self.assertEqual(orch.config["hotkey"], "Ctrl+F10", "with nothing working to keep, the latest choice stays")
        self.assertIs(orch.hotkey_service, replacement)
        self.assertEqual(len(errors(orch)), 1)
        self.assertIn("no working shortcut", errors(orch)[0]["message"].lower())

    def test_rollback_that_also_fails_reports_no_working_shortcut(self):
        orch = make_orchestrator({"hotkey": "F9", "hotkey_mode": "toggle", "hotkey_exclusive": True}, FakeService())
        orch.start_hotkey_listener()
        self._prepare_update(orch)
        applied, saved = self._change(orch, {"hotkey": "Ctrl+F10"},
                                      [FakeService(blocked={"Ctrl+F10"}), FakeService(blocked={"F9"})])
        self.assertFalse(applied)
        self.assertEqual(orch.config["hotkey"], "F9")
        self.assertEqual(len(errors(orch)), 1)
        self.assertIn("no working shortcut", errors(orch)[0]["message"].lower())
        self.assertEqual(orch.notices, [])

    def test_successful_change_is_applied_and_quiet(self):
        orch = make_orchestrator({"hotkey": "F9", "hotkey_mode": "toggle", "hotkey_exclusive": True}, FakeService())
        orch.start_hotkey_listener()
        self._prepare_update(orch)
        replacement = FakeService()
        applied, saved = self._change(orch, {"hotkey": "Ctrl+F10"}, [replacement])
        self.assertTrue(applied)
        self.assertEqual(orch.config["hotkey"], "Ctrl+F10")
        self.assertEqual(saved[-1]["hotkey"], "Ctrl+F10")
        self.assertEqual(errors(orch), [])
        self.assertEqual(orch.notices, [])

    # --- Gap 1: hold-to-mute registration must reflect the real result -------------------

    def test_blocked_mute_at_startup_is_not_marked_registered(self):
        orch = make_orchestrator(
            {"hotkey": "F9", "hotkey_mode": "toggle", "hotkey_exclusive": True,
             "hold_to_mute_enabled": True, "mute_hotkey": "Ctrl+Space"},
            FakeService(blocked={"Ctrl+Space"}),
        )
        orch.start_hotkey_listener()
        self.assertFalse(orch._mute_hotkey_registered)
        self.assertEqual(errors(orch), [])
        self.assertEqual(len(orch.notices), 1)
        self.assertIn("Ctrl+Space", orch.notices[0]["message"])

    def test_working_mute_at_startup_is_marked_registered(self):
        orch = make_orchestrator(
            {"hotkey": "F9", "hotkey_mode": "toggle", "hotkey_exclusive": True,
             "hold_to_mute_enabled": True, "mute_hotkey": "Ctrl+Space"},
            FakeService(),
        )
        orch.start_hotkey_listener()
        self.assertTrue(orch._mute_hotkey_registered)

    def test_enabling_blocked_mute_rolls_back_mute_settings(self):
        orch = make_orchestrator({"hotkey": "F9", "hotkey_mode": "toggle", "hotkey_exclusive": True}, FakeService())
        orch.start_hotkey_listener()
        self._prepare_update(orch)
        restored = FakeService()
        applied, saved = self._change(orch, {"hold_to_mute_enabled": True, "mute_hotkey": "Ctrl+Space"},
                                      [FakeService(blocked={"Ctrl+Space"}), restored])
        self.assertFalse(applied, "Settings must not accept a hold-to-mute key that cannot be registered")
        self.assertFalse(orch.config.get("hold_to_mute_enabled", False))
        self.assertFalse(saved[-1].get("hold_to_mute_enabled", False))
        self.assertFalse(orch._mute_hotkey_registered)
        self.assertNotIn("Ctrl+Space", restored.keys)
        self.assertEqual(errors(orch), [])
        self.assertEqual(len(orch.notices), 1)
        self.assertIn("Ctrl+Space", orch.notices[0]["message"])
        self.assertIn("F9 still works", orch.notices[0]["message"])

    def test_changing_to_blocked_mute_key_keeps_previous_mute_key(self):
        orch = make_orchestrator(
            {"hotkey": "F9", "hotkey_mode": "toggle", "hotkey_exclusive": True,
             "hold_to_mute_enabled": True, "mute_hotkey": "Ctrl+Space"},
            FakeService(),
        )
        orch.start_hotkey_listener()
        self._prepare_update(orch)
        restored = FakeService()
        applied, _ = self._change(orch, {"mute_hotkey": "Ctrl+Alt+M"},
                                  [FakeService(blocked={"Ctrl+Alt+M"}), restored])
        self.assertFalse(applied)
        self.assertEqual(orch.config["mute_hotkey"], "Ctrl+Space")
        self.assertIn("Ctrl+Space", restored.keys)
        self.assertTrue(orch._mute_hotkey_registered)

    # --- Gap 2: an exception while re-registering must not lose the old shortcut ----------

    def test_exception_during_change_restores_previous_shortcut(self):
        class ExplodingService(FakeService):
            def start(self, timeout=3.0):
                raise RuntimeError("message loop could not start")

        orch = make_orchestrator({"hotkey": "F9", "hotkey_mode": "toggle", "hotkey_exclusive": True}, FakeService())
        orch.start_hotkey_listener()
        self._prepare_update(orch)
        restored = FakeService()
        applied, saved = self._change(orch, {"hotkey": "Ctrl+F10"}, [ExplodingService(), restored])
        self.assertFalse(applied)
        self.assertEqual(orch.config["hotkey"], "F9")
        self.assertEqual(saved[-1]["hotkey"], "F9")
        self.assertIs(orch.hotkey_service, restored)
        self.assertTrue(restored.alive)
        self.assertEqual(len(orch.notices), 1)
        self.assertIn("Ctrl+F10", orch.notices[0]["message"])
        self.assertIn("F9 still works", orch.notices[0]["message"])

    def test_exception_at_startup_is_reported(self):
        class ExplodingService(FakeService):
            def start(self, timeout=3.0):
                raise RuntimeError("message loop could not start")

        orch = make_orchestrator({"hotkey": "F9", "hotkey_mode": "toggle", "hotkey_exclusive": True},
                                 ExplodingService())
        result = orch.start_hotkey_listener()
        self.assertIsNotNone(result)
        self.assertFalse(result["primary_ok"])
        self.assertEqual(len(errors(orch)), 1, "a crashed shortcut service must not fail silently")
        self.assertIn("no working shortcut", errors(orch)[0]["message"].lower())

    # --- Gap 3: a working legacy alias counts as something to keep ------------------------

    def test_failed_change_keeps_working_f9_alias(self):
        orch = make_orchestrator({"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle"},
                                 FakeService(blocked={"Ctrl+Shift+Space"}))
        orch.start_hotkey_listener()
        orch.payloads.clear()
        self._prepare_update(orch)
        restored = FakeService(blocked={"Ctrl+Shift+Space"})
        applied, saved = self._change(orch, {"hotkey": "Ctrl+F10"},
                                      [FakeService(blocked={"Ctrl+F10"}), restored])
        self.assertFalse(applied)
        self.assertEqual(orch.config["hotkey"], "Ctrl+Shift+Space")
        self.assertFalse(orch.config.get("hotkey_exclusive", False), "F9 alias must come back")
        self.assertFalse(saved[-1].get("hotkey_exclusive", False))
        self.assertIn("F9", restored.keys)
        self.assertTrue(restored.is_registered(restored.keys.index("F9") + 1))
        errs = errors(orch)
        self.assertEqual(len(errs), 1)
        self.assertIn("Ctrl+F10", errs[0]["message"])
        self.assertIn("F9", errs[0]["message"])
        self.assertNotIn("no working shortcut", errs[0]["message"].lower())

    def test_desktop_notice_shows_tray_warning_without_changing_state(self):
        import desktop_app
        tray = MagicMock()
        hud = MagicMock()
        fake_app = SimpleNamespace(tray=tray, hud=hud)
        desktop_app.FlowPilotApp._handle_notice(
            fake_app, {"level": "warning", "title": "FlowPilot shortcuts", "message": "F9 is in use"}
        )
        tray.show_notification.assert_called_once()
        _, kwargs = tray.show_notification.call_args
        self.assertTrue(kwargs.get("is_warning"))
        self.assertFalse(kwargs.get("is_error", False))
        tray.set_state.assert_not_called()
        hud.update_state.assert_not_called()


class Win32AccessorTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Win32 hotkey service only")
    def test_unstarted_win32_service_reports_nothing_registered(self):
        from engine.hotkey_service import Win32HotkeyService
        svc = Win32HotkeyService()
        hk_id = svc.register("Ctrl+Shift+F12", lambda: None)
        self.assertFalse(svc.is_registered(hk_id))
        self.assertEqual(svc.failed_hotkeys(), ["Ctrl+Shift+F12"])


def _interactive():
    try:
        from tests.notepad_harness import is_interactive_desktop
    except Exception:
        sys.path.insert(0, str(PROJECT_ROOT / "tests"))
        from notepad_harness import is_interactive_desktop
    return is_interactive_desktop()


class RealConflictTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32" and _interactive(),
                         "Real shortcut conflict needs an interactive Windows desktop")
    def test_real_f9_conflict_keeps_dictation_shortcut_working(self):
        from engine.hotkey_service import get_hotkey_service, MOD_NOREPEAT
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        VK_F9 = 0x78
        holder_ready, holder_stop = threading.Event(), threading.Event()
        holder = {"registered": False, "error": 0}

        def hold_f9():
            ok = user32.RegisterHotKey(None, 0xC0DE, MOD_NOREPEAT, VK_F9)
            holder["registered"] = bool(ok)
            holder["error"] = 0 if ok else kernel32.GetLastError()
            holder_ready.set()
            holder_stop.wait(30)
            if ok:
                user32.UnregisterHotKey(None, 0xC0DE)

        thread = threading.Thread(target=hold_f9, daemon=True)
        thread.start()
        self.assertTrue(holder_ready.wait(5))
        self.assertTrue(holder["registered"] or holder["error"] == 1409,
                        f"F9 conflict could not be established: {holder}")

        orch = make_orchestrator(
            {"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle", "hotkey_exclusive": False},
            get_hotkey_service(),
        )
        fired = threading.Event()
        orch.toggle_dictation = fired.set
        try:
            orch.start_hotkey_listener()
            self.assertEqual(errors(orch), [], f"unexpected error payloads: {errors(orch)}")
            self.assertEqual(len(orch.notices), 1, f"notices: {orch.notices}")
            self.assertIn("F9", orch.notices[0]["blocked"])
            time.sleep(0.3)
            keybd = user32.keybd_event
            for vk in (0x11, 0x10, 0x20):
                keybd(vk, 0, 0, 0)
            time.sleep(0.05)
            for vk in (0x20, 0x10, 0x11):
                keybd(vk, 0, 0x0002, 0)
            self.assertTrue(fired.wait(2.0), "Ctrl+Shift+Space did not reach the dictation callback")
        finally:
            orch.stop_hotkey_listener()
            holder_stop.set()
            thread.join(5)


class RealRollbackTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32" and _interactive(),
                         "Real shortcut rollback needs an interactive Windows desktop")
    def test_real_failed_change_keeps_previous_shortcut_working(self):
        """The pre-check passes but the chord is taken by the time it is registered."""
        from engine.hotkey_service import get_hotkey_service, MOD_NOREPEAT, MOD_CONTROL, MOD_ALT
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        VK_F11 = 0x7A
        holder_ready, holder_stop = threading.Event(), threading.Event()
        holder = {"registered": False, "error": 0}

        def hold_target():
            ok = user32.RegisterHotKey(None, 0xC0DF, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_F11)
            holder["registered"] = bool(ok)
            holder["error"] = 0 if ok else kernel32.GetLastError()
            holder_ready.set()
            holder_stop.wait(30)
            if ok:
                user32.UnregisterHotKey(None, 0xC0DF)

        thread = threading.Thread(target=hold_target, daemon=True)
        thread.start()
        self.assertTrue(holder_ready.wait(5))
        self.assertTrue(holder["registered"] or holder["error"] == 1409, f"target not held: {holder}")

        orch = make_orchestrator(
            {"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle", "hotkey_exclusive": True},
            get_hotkey_service(),
        )
        orch.stt = SimpleNamespace(config=None)
        orch.processor = SimpleNamespace(config=None)
        orch.recorder = SimpleNamespace(device=None, set_device=MagicMock())
        fired = threading.Event()
        orch.toggle_dictation = fired.set
        try:
            orch.start_hotkey_listener()
            self.assertEqual(errors(orch), [])
            with patch("engine.orchestrator.save_config", return_value=True), \
                 patch("engine.hotkey_service.Win32HotkeyService.test_hotkey_availability",
                       return_value=(True, "Available")):
                applied = orch.update_config({"hotkey": "Ctrl+Alt+F11"})
            self.assertFalse(applied)
            self.assertEqual(orch.config["hotkey"], "Ctrl+Shift+Space")
            self.assertEqual(errors(orch), [], f"unexpected errors: {errors(orch)}")
            self.assertTrue(any("Ctrl+Alt+F11" in n["message"] and "still works" in n["message"]
                                for n in orch.notices), f"notices: {orch.notices}")
            time.sleep(0.3)
            keybd = user32.keybd_event
            for vk in (0x11, 0x10, 0x20):
                keybd(vk, 0, 0, 0)
            time.sleep(0.05)
            for vk in (0x20, 0x10, 0x11):
                keybd(vk, 0, 0x0002, 0)
            self.assertTrue(fired.wait(2.0), "previous shortcut stopped working after the failed change")
        finally:
            orch.stop_hotkey_listener()
            holder_stop.set()
            thread.join(5)


class _HeldChord:
    """Holds a global shortcut from a helper thread, as another app would."""

    def __init__(self, mods, vk, hk_id):
        self.mods, self.vk, self.hk_id = mods, vk, hk_id
        self.ready, self.stop = threading.Event(), threading.Event()
        self.state = {"registered": False, "error": 0}
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        ok = user32.RegisterHotKey(None, self.hk_id, self.mods, self.vk)
        self.state.update(registered=bool(ok), error=0 if ok else kernel32.GetLastError())
        self.ready.set()
        self.stop.wait(30)
        if ok:
            user32.UnregisterHotKey(None, self.hk_id)

    def __enter__(self):
        self.thread.start()
        assert self.ready.wait(5), "holder thread did not start"
        assert self.state["registered"] or self.state["error"] == 1409, f"chord not held: {self.state}"
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(5)
        return False


class RealMuteRollbackTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32" and _interactive(),
                         "Real hold-to-mute conflict needs an interactive Windows desktop")
    def test_real_blocked_mute_is_refused_and_dictation_keeps_working(self):
        from engine.hotkey_service import get_hotkey_service, MOD_NOREPEAT, MOD_CONTROL, MOD_ALT
        user32 = ctypes.windll.user32
        with _HeldChord(MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, 0x79, 0xC0E0):  # Ctrl+Alt+F10
            orch = make_orchestrator(
                {"hotkey": "Ctrl+Shift+Space", "hotkey_mode": "toggle", "hotkey_exclusive": True},
                get_hotkey_service(),
            )
            orch.stt = SimpleNamespace(config=None)
            orch.processor = SimpleNamespace(config=None)
            orch.recorder = SimpleNamespace(device=None, set_device=MagicMock())
            fired = threading.Event()
            orch.toggle_dictation = fired.set
            try:
                orch.start_hotkey_listener()
                with patch("engine.orchestrator.save_config", return_value=True):
                    applied = orch.update_config({"hold_to_mute_enabled": True, "mute_hotkey": "Ctrl+Alt+F10"})
                self.assertFalse(applied)
                self.assertFalse(orch.config.get("hold_to_mute_enabled", False))
                self.assertFalse(orch._mute_hotkey_registered)
                self.assertEqual(errors(orch), [])
                self.assertTrue(any("Ctrl+Alt+F10" in n["message"] for n in orch.notices), orch.notices)
                time.sleep(0.3)
                for vk in (0x11, 0x10, 0x20):
                    user32.keybd_event(vk, 0, 0, 0)
                time.sleep(0.05)
                for vk in (0x20, 0x10, 0x11):
                    user32.keybd_event(vk, 0, 0x0002, 0)
                self.assertTrue(fired.wait(2.0), "dictation shortcut stopped working after the refused mute change")
            finally:
                orch.stop_hotkey_listener()


if __name__ == "__main__":
    result = unittest.main(exit=False, verbosity=2)
    sys.exit(0 if result.result.wasSuccessful() else 1)
