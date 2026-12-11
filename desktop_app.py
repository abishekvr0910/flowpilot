"""
Feature 32: FlowPilot Native Desktop Application
Native Windows desktop app with:
- Win32 RegisterHotKey global shortcuts (user-selected dictation key)
- Floating microphone HUD (Flow Pill with WS_EX_NOACTIVATE)
- System Tray integration and notifications
- Real-time local Whisper speech recognition
- Context-aware background audio ducking & text injection
"""

import sys
import os
import signal
import threading
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Dispatch isolated user-transform worker BEFORE heavyweight Qt/UI imports so frozen EXEs boot fast.
if "--user-transform-worker" in sys.argv:
    from engine.user_transforms import main as _user_transform_worker_main
    sys.exit(_user_transform_worker_main())

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QObject, Signal, Qt, QTimer

from engine import __version__
from engine.single_instance import SingleInstance
from engine.orchestrator import FlowOrchestrator
from engine.config import load_config, save_config
from ui.floating_hud import FloatingHUD
from ui.theme_overlay import ThemeOverlay
from ui.tray_manager import TrayManager
from ui.settings_dialog import SettingsDialog
from ui.companion_studio import CompanionStudioDialog
from ui.flowpilot_dashboard import FlowPilotDashboard
from ui.setup_wizard import SetupWizardDialog
from ui.companion_visibility_controller import CompanionVisibilityController
from engine.companion_store import get_companion_store
from engine.media_presence import SampledMediaPresence
from engine.preference_learning import get_learning_engine

class StateBridge(QObject):
    state_changed = Signal(dict)
    update_result = Signal(dict)  # emitted from the update-checker thread, delivered on the GUI thread
    notice = Signal(dict)  # non-state warnings from the engine, delivered on the GUI thread

class FlowPilotApp:
    def __init__(self, enforce_single_instance: bool = True):
        # 0. Enforce single instance
        self.single_instance = SingleInstance() if enforce_single_instance else None
        if self.single_instance and self.single_instance.is_already_running():
            print("[FlowPilot] Another instance of FlowPilot is already running. Signaling primary instance to restore window.")
            pipe_name = os.environ.get("FLOWPILOT_PIPE_NAME", "FlowPilot_Desktop_SingleInstance_Pipe")
            if sys.platform == "win32":
                try:
                    import ctypes
                    # Allow primary instance to take foreground focus
                    ctypes.windll.user32.AllowSetForegroundWindow(-1)
                except Exception:
                    pass
            try:
                from PySide6.QtCore import QCoreApplication
                from PySide6.QtNetwork import QLocalSocket
                _qapp = QCoreApplication.instance() or QCoreApplication(sys.argv)
                sock = QLocalSocket()
                sock.connectToServer(pipe_name)
                if sock.waitForConnected(800):
                    sock.write(b"RESTORE\n")
                    sock.flush()
                    sock.waitForReadyRead(800)
                    sock.disconnectFromServer()
            except Exception as exc:
                print(f"[FlowPilot Warning] Single-instance IPC signal failed: {exc}")
            sys.exit(0)

        self.app = QApplication.instance() or QApplication(sys.argv)
        self.app.setApplicationName("FlowPilot")
        self.app.setApplicationDisplayName("FlowPilot Voice Intelligence")
        self.app.setApplicationVersion(__version__)
        self.app.setQuitOnLastWindowClosed(False)

        # Application-wide wheel guard: scrolling over closed dropdowns or unfocused sliders
        # never accidentally changes settings; scroll events are cleanly forwarded to the page.
        from ui.flowpilot_dashboard import _ensure_wheel_guard
        _ensure_wheel_guard(self.app)

        self.bridge = StateBridge()
        self.bridge.update_result.connect(self._on_background_update_result)
        self.config = load_config()

        # If a non-bundled model (e.g. small) is configured but absent, fall back to bundled base on launch
        requested_model = self.config.get("local_model_size", "base")
        if requested_model != "base":
            from engine.stt_engine import STTEngine
            if not STTEngine.is_model_available(requested_model) and STTEngine.is_model_available("base"):
                print(f"[FlowPilot] Configured model '{requested_model}' not found on disk; falling back to bundled 'base'.")
                self.config["local_model_size"] = "base"
                save_config(self.config)

        # 1. Initialize Core Engine Orchestrator
        self.orchestrator = FlowOrchestrator(on_state_change=self._on_engine_state_change)
        self.orchestrator.on_notice = self.bridge.notice.emit

        # 1b. Warm up audio capture without blocking the Qt startup on a USB driver.
        def warmup_microphone():
            try:
                self.orchestrator.warm_microphone_at_startup()
            except Exception as exc:
                print(f"[FlowPilot Warning] Audio pre-roll warmup deferred: {exc}")

        threading.Thread(target=warmup_microphone, daemon=True, name="FlowPilot-MicWarmup").start()

        # 2. Initialize UI Components
        self.hud = FloatingHUD()
        self.tray = TrayManager()
        # Word overlay: separate passive window, off unless a theme is selected.
        self.theme_overlay = ThemeOverlay()
        self.theme_overlay.set_anchor(self.hud)
        self._theme_catalog = None
        self._active_theme = None
        self._reload_themes(announce=False)
        self.dashboard = FlowPilotDashboard(
            config=self.config,
            on_save_config=self._on_save_settings,
            on_dictate=self.orchestrator.toggle_dictation,
            personalization=self.orchestrator.personalization
        )
        self.visibility = CompanionVisibilityController(
            self.hud, get_companion_store(), get_learning_engine(),
            media=SampledMediaPresence(interval_seconds=2.0),
        )
        self.visibility.decision_changed.connect(self._on_visibility_changed)
        self.visibility.error.connect(self._on_visibility_error)
        self.settings_dlg = None
        self.studio_dlg = None

        hk_str = self.config.get("hotkey", "Ctrl+Shift+Space")
        hk_mode = self.config.get("hotkey_mode", "toggle")
        self.hud.set_hotkey_info(hk_str, hk_mode)
        self.tray.set_hotkey_info(hk_str, hk_mode)
        cur_lang = self.config.get("language", "auto")
        is_trans = self.config.get("translate_to_english", False)
        self.tray.set_language_info(cur_lang, is_trans)

        # Initialize single-instance IPC server for restoring dashboard
        self._ipc_pipe_name = os.environ.get("FLOWPILOT_PIPE_NAME", "FlowPilot_Desktop_SingleInstance_Pipe")
        self._ipc_server = None
        self._init_single_instance_server()

        # 3. Connect UI Signals
        self.bridge.state_changed.connect(self._handle_state_update)
        self.bridge.notice.connect(self._handle_notice)
        self.bridge.state_changed.connect(self.visibility.set_state_hint)

        # Dashboard triggers
        self.hud.dashboard_requested.connect(self.show_dashboard)
        self.tray.dashboard_requested.connect(self.show_dashboard)
        self.dashboard.companion_changed.connect(self._on_companion_switched_from_dashboard)
        self.dashboard.companion_settings_applied.connect(self._on_companion_applied)
        self.dashboard.show_companion_requested.connect(self.visibility.show_now)
        self.dashboard.companion_visibility_requested.connect(self.visibility.set_mode)
        self.dashboard.dictate_requested.connect(self.orchestrator.toggle_dictation)

        # Unified dictation triggers: Floating HUD button & Tray click & Hotkeys
        self.hud.toggle_requested.connect(self.orchestrator.toggle_dictation)
        self.tray.toggle_requested.connect(self.orchestrator.toggle_dictation)

        # Emergency cancel triggers
        self.hud.cancel_requested.connect(self.orchestrator.cancel_dictation)
        self.tray.cancel_requested.connect(self.orchestrator.cancel_dictation)

        # Recovery triggers (matching Wispr Shift+Alt+Z / Shift+Alt+X)
        self.hud.recopy_requested.connect(self._on_recopy_last)
        self.tray.recopy_requested.connect(self._on_recopy_last)
        self.tray.reinject_requested.connect(self._on_reinject_last)

        self.hud.settings_requested.connect(self.show_settings)
        self.tray.settings_requested.connect(self.show_settings)

        # Language and Translation triggers
        self.tray.language_changed.connect(self._on_tray_language_changed)
        self.tray.cycle_language_requested.connect(self.cycle_language_quick_switch)
        self.tray.translate_toggled.connect(self._on_tray_translate_toggled)

        # Companion Studio triggers
        self.hud.studio_requested.connect(self.show_companion_studio)
        self.tray.studio_requested.connect(self.show_companion_studio)
        self.tray.restore_hud_requested.connect(self.restore_hud)

        self.tray.toggle_hud_requested.connect(self.toggle_hud_visibility)
        self.tray.show_now_requested.connect(self.visibility.show_now)
        self.tray.visibility_mode_requested.connect(self.visibility.set_mode)
        self.tray.switch_visual_requested.connect(self.hud.toggle_visual_style)
        self.tray.reload_themes_requested.connect(self._on_reload_themes_clicked)
        self.tray.theme_selected.connect(self._on_theme_selected)
        self.tray.ducking_toggled.connect(self._on_ducking_toggled)
        self.tray.smart_pause_toggled.connect(self._on_smart_pause_toggled)

        self.hud.quit_requested.connect(self.quit)
        self.tray.quit_requested.connect(self.quit)

        # 4. Position Floating Robot Mascot Companion (Restore saved position or default to bottom right)
        screen = self.app.primaryScreen()
        if screen:
            geom = screen.availableGeometry()
            saved_x = self.config.get("hud_x")
            saved_y = self.config.get("hud_y")
            if saved_x is not None and saved_y is not None and saved_x > 20 and saved_y > 20:
                x = max(geom.left() + 20, min(saved_x, geom.right() - self.hud.width() - 20))
                y = max(geom.top() + 20, min(saved_y, geom.bottom() - self.hud.height() - 20))
                self.hud.move(x, y)
            else:
                x = geom.right() - self.hud.width() - 24
                y = geom.bottom() - self.hud.height() - 140
                self.hud.move(x, y)
        self.visibility.start()

        # 5. Background Software Update Checker (Startup + 24h periodic check)
        self._update_timer = QTimer(self.app)
        self._update_timer.setInterval(86400 * 1000)  # 24 hours
        self._update_timer.timeout.connect(self._trigger_background_update_check)
        self._update_timer.start()

        # Warmup check: runs 5 seconds after startup if enabled
        if self.config.get("check_for_updates", True):
            QTimer.singleShot(5000, self._trigger_background_update_check)

        # Show setup wizard on first run, or master application dashboard window
        if enforce_single_instance and not os.environ.get("CI") and not os.environ.get("FLOWPILOT_HEADLESS"):
            if not self.config.get("first_run_completed", False):
                self.show_setup_wizard()
            else:
                self.show_dashboard()

        # 4b. Keep transforms bound when the dictation shortcut is changed live.
        try:
            self.orchestrator.add_auxiliary_hotkey("Ctrl+Alt+T", self._on_transforms_hotkey)
        except Exception as _e:
            print(f"[FlowPilot Warning] Transforms hotkey registration deferred: {_e}")

        try:
            self.orchestrator.add_auxiliary_hotkey("Ctrl+Alt+L", self.cycle_language_quick_switch)
        except Exception as _e:
            print(f"[FlowPilot Warning] Language quick-switch hotkey registration deferred: {_e}")

        # 5. Start Global Win32 Hotkey Service
        self.orchestrator.start_hotkey_listener()
        print("\n============================================================")
        print("   FLOWPILOT NATIVE DESKTOP APPLICATION ACTIVE")
        print("============================================================")
        print(f"[*] Dictation shortcut: '{hk_str}' ({hk_mode}); paste last: 'Ctrl + Alt + V'; transforms: 'Ctrl + Alt + T'")
        if not self.config.get("hotkey_exclusive", False):
            print("[*] Legacy dictation aliases remain active until you choose a shortcut in Settings: F9, Ctrl + Alt + Space")
        print("[*] Robot Companion:  Pilot Active (Draggable to any corner)")
        print("[*] System Tray:      Active")
        print("============================================================\n")

    def _on_engine_state_change(self, payload: dict):
        # Dispatches thread-safe from engine worker threads into Qt GUI thread
        self.bridge.state_changed.emit(payload)

    def _handle_state_update(self, payload: dict):
        state = payload.get("state", "idle")
        confirmed = payload.get("injection_confirmed", True)
        notice = payload.get("notice")

        # When injection into destination window could not be physically verified
        # Truthful status is updated on HUD and tray tooltip; do not fire intrusive OS warning toast
        if state in ("pasted", "success") and not confirmed:
            state = "unverified"
            payload["state"] = "unverified"

        self.hud.update_state(state, payload)
        self.tray.set_state(state)
        self._feed_theme_overlay(payload)

        # Sync with dashboard components
        if hasattr(self, 'dashboard') and self.dashboard:
            is_recording = state in ("listening", "recording")
            self.dashboard.scratchpad_view.set_recording_state(is_recording)
            if state in ("pasted", "success") and not payload.get("recovery_action", False):
                fmt_text = payload.get("text") or payload.get("formatted_text")
                if fmt_text:
                    if self.dashboard.scratchpad_view.editor.hasFocus():
                        self.dashboard.scratchpad_view.insert_text(fmt_text)
                    if self.dashboard.notetaker_view.engine.is_recording:
                        self.dashboard.notetaker_view.append_segment(fmt_text)
                    if hasattr(self.dashboard, 'history_view'):
                        self.dashboard.history_view.reload_history()

        if payload.get("recovery_action", False):
            if state in ("pasted", "success"):
                prior_status = self.orchestrator.last_dictation.get("prior_injection_status") if hasattr(self, "orchestrator") and isinstance(getattr(self.orchestrator, "last_dictation", None), dict) else None
                was_unverified = (prior_status == "sent_unverified")
                if confirmed:
                    self.tray.show_notification("FlowPilot: Confirmed Inserted", "Last dictation physically verified in target window.")
                else:
                    msg = "Keystrokes sent to target window (unverified target buffer)."
                    if was_unverified:
                        msg += " Prior attempt was also unverified; please check for duplicate text."
                    self.tray.show_notification("FlowPilot: Sent (Unverified)", msg, is_warning=True)
            elif notice == "Copied last dictation to clipboard":
                self.tray.show_notification("FlowPilot: Copied", "Last dictation copied to clipboard.")

        if state == "error":
            err = payload.get("message", "Unknown error")
            self.tray.show_notification("FlowPilot Error", err, is_error=True)

    # -------------------------------------------------------------
    # Word theme overlay (opt-in, never inserts text)
    # -------------------------------------------------------------
    def _reduced_motion_enabled(self) -> bool:
        try:
            return bool(get_companion_store().get_all().get("reduced_motion", False))
        except Exception:
            return False

    def _reload_themes(self, announce: bool = True) -> None:
        """Discover packs, keep the previous theme if the request fails."""
        from engine import theme_loader

        if getattr(self, "theme_overlay", None) is None:
            return

        catalog = theme_loader.discover()
        self._theme_catalog = catalog

        requested = str(self.config.get("overlay_theme", "none") or "none")
        manifest, message = theme_loader.select(catalog, requested, self._active_theme)
        self._active_theme = manifest
        self.config["overlay_theme"] = manifest.id if manifest is not None else "none"

        self.theme_overlay.set_reduced_motion(self._reduced_motion_enabled())
        self.theme_overlay.apply_theme(manifest)

        if hasattr(self, "tray") and self.tray:
            self.tray.rebuild_theme_menu(
                [(theme.id, theme.name) for theme in catalog.themes],
                manifest.id if manifest is not None else "none",
            )
            status = message
            if catalog.issues:
                status += f" · {len(catalog.issues)} pack(s) skipped"
            self.tray.set_theme_status(status)

        if announce:
            print(f"[FlowPilot Themes] {message}")
            print(f"[FlowPilot Themes] roots → {catalog.describe_roots()}")
            for issue in catalog.issues:
                print(f"[FlowPilot Themes] skipped {issue.describe()}")

    def _on_reload_themes_clicked(self) -> None:
        self._reload_themes(announce=True)

    def _on_theme_selected(self, theme_id: str) -> None:
        self.config["overlay_theme"] = theme_id
        try:
            save_config(self.config)
        except Exception as exc:
            print(f"[FlowPilot Warning] Could not persist theme choice: {exc}")
        self._reload_themes(announce=True)
        if self._active_theme is None:
            self.theme_overlay.dismiss()

    def _feed_theme_overlay(self, payload: dict) -> None:
        """Drive the overlay from engine state payloads. It only observes."""
        overlay = getattr(self, "theme_overlay", None)
        if overlay is None:
            return
        try:
            state = str(payload.get("state", "")).lower()
            session_id = str(payload.get("session_id", "") or "")

            if state == "audio_level":
                overlay.set_level(payload.get("level", 0.0))
                return
            if state in ("starting", "starting_recording", "listening", "recording"):
                # A new session clears lingering words; a perching character stays.
                overlay.begin_session(session_id)
                overlay.clear_words()
                return
            if state in ("cancelled", "error"):
                # Includes blocked password fields: no words, and never a hop.
                overlay.end_session(session_id)
                overlay.clear_words()
                return
            if getattr(self, "_active_theme", None) is None:
                return

            from engine.speech_events import final_event_from_state

            event = final_event_from_state(payload)
            if event is not None:
                overlay.show_utterance(event.text, anchor=self.hud, session_id=event.session_id)
        except Exception as exc:
            print(f"[FlowPilot Warning] Theme overlay: {exc}")

    def _handle_notice(self, payload: dict):
        """Show an engine warning without changing HUD or tray state."""
        self.tray.show_notification(
            payload.get("title", "FlowPilot"),
            payload.get("message", ""),
            is_warning=True,
        )

    def _on_transforms_hotkey(self):
        try:
            from engine.transforms_engine import get_transforms_engine
            sel_text = get_transforms_engine().get_selected_text_from_active_window()
            if hasattr(self, 'dashboard') and self.dashboard:
                self.dashboard.open_transforms(sel_text)
        except Exception as _e:
            print(f"[FlowPilot Warning] Transforms hotkey handling: {_e}")

    def _init_single_instance_server(self):
        try:
            from PySide6.QtNetwork import QLocalServer
            QLocalServer.removeServer(self._ipc_pipe_name)
            self._ipc_server = QLocalServer(self.app)
            self._ipc_server.newConnection.connect(self._on_ipc_connection)
            if not self._ipc_server.listen(self._ipc_pipe_name):
                print(f"[FlowPilot Warning] Failed to listen on single-instance pipe: {self._ipc_pipe_name}")
        except Exception as exc:
            print(f"[FlowPilot Warning] Could not start single-instance IPC server: {exc}")

    def _on_ipc_connection(self):
        try:
            sock = self._ipc_server.nextPendingConnection()
            if sock:
                self.show_dashboard()
                sock.write(b"ACK\n")
                sock.flush()
                sock.disconnectFromServer()
        except Exception as exc:
            print(f"[FlowPilot Warning] Error handling IPC connection: {exc}")

    def show_dashboard(self):
        if hasattr(self, 'dashboard') and self.dashboard:
            self.dashboard.showNormal()
            self.dashboard.show()
            self.dashboard.raise_()
            self.dashboard.activateWindow()
            if sys.platform == "win32":
                try:
                    import ctypes
                    user32 = ctypes.windll.user32
                    hwnd = int(self.dashboard.winId())
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    user32.BringWindowToTop(hwnd)
                    user32.SetForegroundWindow(hwnd)
                except Exception:
                    pass

    def show_setup_wizard(self):
        if not hasattr(self, 'wizard_dlg') or not self.wizard_dlg:
            self.wizard_dlg = SetupWizardDialog(self.dashboard, config=self.config)
            self.wizard_dlg.setup_completed.connect(self._on_save_settings)
            self.wizard_dlg.setup_completed.connect(self.show_dashboard)
            self.wizard_dlg.background_model_result.connect(self._on_background_model)
        self.wizard_dlg.show()
        self.wizard_dlg.raise_()
        self.wizard_dlg.activateWindow()

    def _on_background_model(self, config: dict, message: str):
        """A model download started in the setup wizard ended after it closed."""
        if config and self._on_save_settings(config) is False:
            message = "The new speech model is installed but could not be loaded. Choose it in Settings."
        self.tray.show_notification("FlowPilot", message)

    def _on_companion_switched_from_dashboard(self, asset_id: str):
        self.hud.set_visual_style(asset_id)
        if asset_id == "kitty":
            self.hud._cat_palette = "orange tabby"
        elif asset_id == "dog":
            self.hud._cat_palette = "shiba inu"
        elif asset_id in ("fox", "dino", "ghost", "bunny", "pikachu", "charmander", "gengar", "eevee"):
            self.hud._cat_palette = asset_id
        self.hud._cat_pixmap_cache.clear()
        self.hud.update()

    def toggle_hud_visibility(self):
        self.visibility.toggle()

    def restore_hud(self):
        if self.visibility.store.get("visibility_mode") == "hidden":
            self.visibility.set_mode(self.visibility.store.get("last_visible_mode", "smart"))
        self.visibility.show_now()
        self.hud.set_presentation("normal")
        self.hud.snap_to_corner("bottom_right")
        self.visibility.refresh(force=True)

    def _on_visibility_changed(self, presentation: str, reason: str):
        mode = self.visibility.store.get("visibility_mode", "smart")
        self.tray.set_visibility_status(mode, presentation, reason)
        self.dashboard.home_page.set_visibility_status(presentation, reason)
        if presentation == "hidden" and getattr(self, "theme_overlay", None) is not None:
            self.theme_overlay.dismiss()

    def _on_visibility_error(self, message: str):
        self.tray.show_notification("Companion setting not saved", message, is_error=True)
        self.dashboard.home_page.refresh()

    def _on_ducking_toggled(self, enabled: bool):
        self.orchestrator.ducker.duck_mode = "mute" if enabled else "off"
        print(f"[FlowPilot] Audio ducking mode set to: {self.orchestrator.ducker.duck_mode}")

    def _on_smart_pause_toggled(self, enabled: bool):
        self.orchestrator.config["smart_pause_during_calls"] = enabled
        if enabled:
            from engine.media_presence import SampledCaptureMonitor, NullCaptureMonitor
            if not hasattr(self.orchestrator, "capture_monitor") or isinstance(self.orchestrator.capture_monitor, NullCaptureMonitor):
                # Replace NullCaptureMonitor with real monitor
                self.orchestrator.capture_monitor = SampledCaptureMonitor(interval_seconds=1.0)
                self.orchestrator.capture_monitor.start()
        else:
            # Stop monitoring
            if hasattr(self.orchestrator, "capture_monitor") and hasattr(self.orchestrator.capture_monitor, "stop"):
                self.orchestrator.capture_monitor.stop()
            from engine.media_presence import NullCaptureMonitor
            self.orchestrator.capture_monitor = NullCaptureMonitor()
        print(f"[FlowPilot] Smart Pause During Calls: {'enabled' if enabled else 'disabled'}")

    def show_settings(self):
        if not self.settings_dlg:
            self.settings_dlg = SettingsDialog(
                self.orchestrator.config,
                self._on_save_settings,
                personalization=self.orchestrator.personalization
            )
        self.settings_dlg.show()
        self.settings_dlg.raise_()
        self.settings_dlg.activateWindow()

    def _on_save_settings(self, new_config: dict):
        if not self.orchestrator.update_config(new_config):
            return False
        self.config = new_config
        if hasattr(self, "dashboard"):
            self.dashboard.config = dict(new_config)
            self.dashboard.home_page.refresh()
        hk_str = self.orchestrator.config.get("hotkey", "Ctrl+Shift+Space")
        hk_mode = self.orchestrator.config.get("hotkey_mode", "toggle")
        self.hud.set_hotkey_info(hk_str, hk_mode)
        self.tray.set_hotkey_info(hk_str, hk_mode)
        self.tray.set_language_info(
            self.config.get("language", "auto"),
            self.config.get("translate_to_english", False)
        )
        if getattr(self, "theme_overlay", None) is not None:
            self.theme_overlay.set_reduced_motion(self._reduced_motion_enabled())
            if self.config.get("overlay_theme", "none") != (
                self._active_theme.id if self._active_theme else "none"
            ):
                self._reload_themes(announce=False)
        return True

    def cycle_language_quick_switch(self):
        """Quickly cycles dictation language between English (en) -> Tamil (ta) -> Polish (pl) -> Auto."""
        cycle = ["en", "ta", "pl", "auto"]
        current = self.config.get("language", "auto").lower()
        try:
            next_idx = (cycle.index(current) + 1) % len(cycle)
        except ValueError:
            next_idx = 0
        self._on_tray_language_changed(cycle[next_idx])

    def _on_tray_language_changed(self, lang_code: str):
        NAMES = {
            "en": "English",
            "ta": "Tamil (Tanglish)",
            "pl": "Polish (Polski)",
            "auto": "Auto-Detect (99 Languages)"
        }
        self.config["language"] = lang_code
        # Auto-promote to small model if switching to Tamil/Polish and small model is actually installed
        from engine.stt_engine import STTEngine
        has_small = False
        try:
            small_path = STTEngine.resolve_model_path("small")
            has_small = bool(small_path and os.path.isfile(os.path.join(small_path, "model.bin")))
            if lang_code in ("ta", "pl") and self.config.get("local_model_size") in ("tiny", "base") and has_small:
                self.config["local_model_size"] = "small"
        except Exception:
            pass

        save_config(self.config)
        self.orchestrator.update_config(self.config)
        has_ta_specialist = False
        if lang_code == "ta" and hasattr(self.orchestrator, "stt"):
            has_ta_specialist = self.orchestrator.stt.is_specialist_available("ta")
            if has_ta_specialist:
                self.orchestrator.stt.preload_specialist_model("ta")
        self.tray.set_language_info(lang_code, self.config.get("translate_to_english", False))
        lang_name = NAMES.get(lang_code, lang_code.upper())
        if lang_code == "ta" and not has_ta_specialist and not self.config.get("translate_to_english", False):
            self.tray.show_notification(
                "Tamil Model Recommended",
                f"Active: {lang_name}. Open Settings to download the 131 MB Tamil Specialist model.",
                is_warning=True,
            )
        elif lang_code == "pl" and not has_small and self.config.get("local_model_size") != "small":
            self.tray.show_notification(
                "Polish Model Recommended",
                f"Active: {lang_name}. Open Settings to download the 461 MB Multilingual model for best Polish accuracy.",
                is_warning=True,
            )
        else:
            self.tray.show_notification("Dictation Language Updated", f"Active: {lang_name} (Cycle: Ctrl+Alt+L)")
        print(f"[FlowPilot] Dictation language switched to: {lang_name} [{lang_code}]")

    def _on_tray_translate_toggled(self, enabled: bool):
        self.config["translate_to_english"] = enabled
        save_config(self.config)
        self.orchestrator.update_config(self.config)
        status_str = "ENABLED (Foreign speech -> English)" if enabled else "DISABLED (Standard native dictation)"
        self.tray.show_notification("FlowPilot Translation", f"Real-time speech translation: {status_str}")

    def _on_reinject_last(self):
        self.orchestrator.re_inject_last()

    def _on_recopy_last(self):
        self.orchestrator.re_copy_last()

    def show_companion_studio(self):
        # Open Studio window safely with keyboard focus enabled for custom creation
        if not self.studio_dlg:
            self.studio_dlg = CompanionStudioDialog()
            self.studio_dlg.applied.connect(self._on_companion_applied)
        self.studio_dlg.show()
        self.studio_dlg.raise_()
        self.studio_dlg.activateWindow()

    def _on_companion_applied(self, payload: dict):
        if payload.get("action") == "show_live":
            self.visibility.show_now()
            return
        if payload.get("action") == "rule_changed":
            self.visibility.refresh(force=True)
            return

        # Synchronize live companion with applied companion store state
        if "selected_asset_id" in payload:
            self.hud.set_visual_style(payload["selected_asset_id"])
        if "cat_palette" in payload:
            self.hud._cat_palette = payload["cat_palette"]
            self.hud._cat_pixmap_cache.clear()
        if "cat_sound" in payload:
            self.hud._cat_sound = bool(payload["cat_sound"])
        if "appearance_locked" in payload:
            self.hud._appearance_locked = bool(payload["appearance_locked"])
        if "motion_preset" in payload:
            self.hud._motion_preset = payload["motion_preset"]
        if "reduced_motion" in payload:
            self.hud._reduced_motion = bool(payload["reduced_motion"])
            self.hud._sync_animation_timer()
        if "snap_corner" in payload:
            self.hud.snap_to_corner(payload["snap_corner"])

        self.hud.update()
        self.visibility.refresh(force=True)

    def _trigger_background_update_check(self):
        if not self.config.get("check_for_updates", True):
            return
        try:
            from engine.update_checker import get_update_checker
            get_update_checker().check_for_updates_async(
                self.config,
                on_result=self.bridge.update_result.emit,
                force=False
            )
        except Exception as exc:
            print(f"[FlowPilot Warning] Update check failed to initiate: {exc}")

    def _on_background_update_result(self, result: dict):
        if result.get("update_available"):
            v = result.get("latest_version")
            url = result.get("release_url")
            print(f"[FlowPilot] Update available: v{v} ({url})")
            if hasattr(self, "tray") and self.tray:
                self.tray.show_notification(
                    "FlowPilot Update Available",
                    f"FlowPilot v{v} is available. Open Settings to view release details."
                )

    def quit(self):
        print("[FlowPilot] Shutting down cleanly...")
        self.visibility.stop()
        self.orchestrator.stop_hotkey_listener()
        try:
            self.orchestrator.ducker.stop_ducking()
        except Exception:
            pass
        try:
            self.orchestrator.recorder.close()
        except Exception:
            pass
        if hasattr(self, '_ipc_server') and self._ipc_server:
            try:
                self._ipc_server.close()
                from PySide6.QtNetwork import QLocalServer
                QLocalServer.removeServer(self._ipc_pipe_name)
            except Exception:
                pass
        if hasattr(self, 'single_instance') and self.single_instance:
            self.single_instance.release()
        if hasattr(self, 'dashboard') and self.dashboard:
            self.dashboard._force_close = True
            self.dashboard.close()
        self.hud.close()
        if getattr(self, "theme_overlay", None) is not None:
            self.theme_overlay.dismiss()
            self.theme_overlay.close()
        self.app.quit()

    def run(self):
        return self.app.exec()

def run_self_test() -> int:
    """Headless self-test validating that the bundled model and STT pipeline can transcribe acoustic audio offline."""
    import time
    import os
    print("=" * 65)
    print("FLOWPILOT STANDALONE OFFLINE DICTATION SELF-TEST")
    print("=" * 65)
    try:
        from engine.stt_engine import STTEngine
        from engine.config import load_config

        cfg = load_config()
        cfg["engine_mode"] = "local"
        cfg["local_model_size"] = "base"

        resolved_path = STTEngine.resolve_model_path("base")
        print(f"[Self-Test] Resolved offline model path: {resolved_path}")
        assert os.path.exists(resolved_path), f"Resolved model path does not exist: {resolved_path}"

        stt = STTEngine(cfg)
        print("[Self-Test] Loading model...")
        stt.preload_model()

        print("[Self-Test] Synthesizing speech fixture via SAPI...")
        import win32com.client
        import tempfile
        sp = win32com.client.Dispatch("SAPI.SpVoice")
        fs = win32com.client.Dispatch("SAPI.SpFileStream")
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tmp_wav = tf.name
        try:
            fs.Open(tmp_wav, 3)
            sp.AudioOutputStream = fs
            sp.Speak("FlowPilot offline dictation verified")
            fs.Close()
            with open(tmp_wav, "rb") as f:
                wav_bytes = f.read()
        finally:
            if os.path.isfile(tmp_wav):
                try:
                    os.unlink(tmp_wav)
                except Exception:
                    pass

        print(f"[Self-Test] Transcribing {len(wav_bytes)} bytes audio buffer...")
        t0 = time.time()
        res = stt.transcribe(wav_bytes)
        t_trans = time.time() - t0
        text = res.get("text", "") if isinstance(res, dict) else str(res)
        print(f"[Self-Test] Transcription output: '{text}' (in {t_trans:.2f}s)")
        assert any(k in text.lower() for k in ("offline", "flowpilot", "dictation", "verified")), f"Unexpected transcription: {text}"
        from engine.writing_intelligence import WritingIntelligence
        corrected = WritingIntelligence().polish(
            "schedule it for Tuesday actually Wednesday", mode="polished", style="professional"
        )["text"]
        assert "Wednesday" in corrected and "Tuesday" not in corrected, corrected
        print("[Self-Test] PASSED: Bundled model transcribed speech and local correction logic passed.")
        return 0
    except Exception as e:
        print(f"[Self-Test] FAILED: {e}")
        import traceback
        traceback.print_exc()
        return 1

def run_self_test_tamil() -> int:
    """Headless self-test validating offline Tamil dictation and Tanglish transliteration on authentic speech."""
    import time
    import os
    print("=" * 65)
    print("FLOWPILOT OFFLINE TAMIL & TANGLISH DICTATION SELF-TEST")
    print("=" * 65)
    try:
        from engine.stt_engine import STTEngine
        from engine.context_processor import ContextProcessor
        from engine.transliteration import apply_transliteration_if_enabled

        from engine.onnx_asr.harness import get_specialist_harness
        has_specialist = get_specialist_harness().is_available("ta")
        small_path = STTEngine.resolve_model_path("small")
        has_small = bool(small_path and os.path.isfile(os.path.join(small_path, "model.bin")))
        fallback_size = "small" if has_small else "base"
        resolved_path = STTEngine.resolve_model_path(fallback_size)
        print(f"[Self-Test Tamil] Specialist available: {has_specialist} | Whisper fallback ({fallback_size}): {resolved_path}")
        assert has_specialist or has_small, "Neither IndicConformer Tamil nor Whisper small model is installed locally."

        stt = STTEngine({"local_model_size": fallback_size, "cpu_threads": min(4, os.cpu_count() or 2)})
        if not has_specialist:
            stt.preload_model()

        base_dir = os.path.dirname(__file__)
        candidates = [
            os.path.join(base_dir, "private", "corpus", "ta", "ta-conv-01.commonvoice-fixture.wav"),
            os.path.join(base_dir, "tests", "fixtures", "ta-commonvoice-sample.wav"),
            os.path.join(base_dir, "private", "corpus", "ta", "ta-conv-01.wav"),
        ]
        fixture_path = next((p for p in candidates if os.path.isfile(p)), candidates[0])
        if not os.path.isfile(fixture_path):
            print(f"[Self-Test Tamil] SKIP: fixture {fixture_path} not found")
            return 0

        with open(fixture_path, "rb") as f:
            wav_bytes = f.read()

        print(f"[Self-Test Tamil] Transcribing authentic Tamil dialogue clip ({len(wav_bytes)} bytes)...")
        t0 = time.time()
        res = stt.transcribe(wav_bytes, language="ta")
        t_trans = time.time() - t0
        raw_text = res.get("text", "")
        print(f"[Self-Test Tamil] Raw Tamil output: '{raw_text}' (in {t_trans:.2f}s)")
        assert any(k in raw_text for k in ("வணக்கம்", "எப்படி", "இருக்கீ")), f"Unexpected Tamil text: {raw_text}"

        proc = ContextProcessor({"active_tone_mode": "conversational"})
        formatted = proc.process(raw_text, language="ta")

        tanglish = apply_transliteration_if_enabled(formatted, "ta", {"tamil_script_mode": "tanglish"})
        print(f"[Self-Test Tamil] Tanglish transliteration: '{tanglish}'")
        assert any(k in tanglish.lower() for k in ("vanakkam", "eppadi", "iruk")), f"Unexpected Tanglish text: {tanglish}"

        print("[Self-Test Tamil] PASSED: Offline Tamil recognition and Tanglish transliteration verified.")
        return 0
    except Exception as e:
        print(f"[Self-Test Tamil] FAILED: {e}")
        import traceback
        traceback.print_exc()
        return 1

def main():
    # Handle Ctrl+C in terminal cleanly
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    if "--version" in sys.argv or "-v" in sys.argv:
        print(f"FlowPilot {__version__}")
        sys.exit(0)
    if "--self-test-tamil" in sys.argv:
        sys.exit(run_self_test_tamil())
    if "--self-test" in sys.argv or "--smoke-test" in sys.argv:
        sys.exit(run_self_test())
    app = FlowPilotApp()
    sys.exit(app.run())

if __name__ == "__main__":
    main()
