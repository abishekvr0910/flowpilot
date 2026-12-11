"""
Automated Test for FlowPilot SettingsDialog & Hotkey Conflict Inspector
"""

import sys
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QApplication

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ui.settings_dialog import SettingsDialog
from engine.hotkey_service import Win32HotkeyService
from engine.personalization import PersonalizationEngine

def test_settings_dialog_components():
    print("=" * 60)
    print("TEST: SETTINGS DIALOG & HOTKEY CONFLICT INSPECTOR")
    print("=" * 60)

    app = QApplication.instance() or QApplication(sys.argv)

    saved_config = {}
    def on_save_callback(cfg):
        nonlocal saved_config
        saved_config = dict(cfg)

    initial_config = {
        "beam_size": 3,
        "local_model_size": "base",
        "language": "en",
        "active_tone_mode": "developer",
        "hotkey": "Ctrl+Shift+Space",
        "hotkey_mode": "toggle",
        "ducking_enabled": True,
        "sound_effects_enabled": True,
        "history": []
    }

    dialog = SettingsDialog(
        config=initial_config,
        on_save=on_save_callback,
        personalization=PersonalizationEngine(storage_path=PROJECT_ROOT / "config" / "test_personalization.json")
    )

    print("[1] SettingsDialog initialized successfully.")

    # Check mode selection
    assert dialog.radio_toggle.isChecked() is True
    assert dialog.radio_ptt.isChecked() is False
    assert dialog.combo_word_search.currentData() == 3
    dialog.combo_word_search.setCurrentIndex(dialog.combo_word_search.findData(5))
    print("[2] Initial mode correctly reflects 'toggle'.")

    # Switch to push-to-talk
    dialog.radio_ptt.setChecked(True)
    assert dialog.radio_ptt.isChecked() is True
    print("[3] Successfully switched to Push-to-Talk mode.")

    # Test hotkey availability on current hotkey
    dialog.combo_shortcut.setEditText("Ctrl+Shift+Space")
    dialog._test_current_hotkey()
    assert "Available" in dialog.lbl_hotkey_status.text() or "Currently active" in dialog.lbl_hotkey_status.text()
    print(f"[4] Hotkey check on 'Ctrl+Shift+Space': {dialog.lbl_hotkey_status.text()}")

    # Test hotkey check on Win+Ctrl+Space (known Windows reserved collision)
    dialog.combo_shortcut.setEditText("Ctrl+Win+Space")
    dialog._test_current_hotkey()
    assert "Conflict" in dialog.lbl_hotkey_status.text()
    print(f"[5] Hotkey check on 'Ctrl+Win+Space': {dialog.lbl_hotkey_status.text()}")

    # Test hotkey check on modifier-only 'Ctrl+Win'
    dialog.combo_shortcut.setEditText("Ctrl+Win")
    dialog._test_current_hotkey()
    assert "Modifier-only" in dialog.lbl_hotkey_status.text()
    print(f"[6] Hotkey check on modifier-only 'Ctrl+Win': {dialog.lbl_hotkey_status.text()}")

    # Test hotkey check on an available key
    avail_key = None
    for cand in ["F8", "F10", "F11", "Ctrl+Shift+F8"]:
        dialog.combo_shortcut.setEditText(cand)
        dialog._test_current_hotkey()
        if "Available" in dialog.lbl_hotkey_status.text():
            avail_key = cand
            break
    assert avail_key is not None, "At least one candidate hotkey must be available"
    print(f"[7] Hotkey check on available key '{avail_key}': {dialog.lbl_hotkey_status.text()}")

    # Test saving settings (mock QMessageBox.information to prevent modal block)
    from PySide6.QtWidgets import QMessageBox
    orig_info = QMessageBox.information
    QMessageBox.information = lambda *args, **kwargs: None
    try:
        dialog._save_settings()
    finally:
        QMessageBox.information = orig_info
    assert saved_config.get("hotkey_mode") == "push_to_talk"
    assert saved_config["beam_size"] == 5
    assert saved_config.get("hotkey") == avail_key
    assert saved_config.get("hotkey_exclusive") is True
    assert saved_config.get("ducking_enabled") is True
    print(f"[8] Saved settings verified: hotkey='{avail_key}', hotkey_mode='push_to_talk'.")

    # A FlowPilot-owned recovery key must never be saved as the dictation key.
    dialog.combo_shortcut.setEditText("Alt+Shift+Z")
    with patch.object(QMessageBox, "warning") as warn:
        dialog._save_settings()
        warn.assert_called_once()
    assert saved_config["hotkey"] == avail_key
    assert "Paste last" in dialog.lbl_hotkey_status.text()
    print("[9] Reserved recovery shortcut rejected without changing saved settings.")

    # F9 remains a valid personal choice; saving it must preserve the chosen mode.
    dialog.combo_shortcut.setEditText("F9")
    with patch.object(Win32HotkeyService, "test_hotkey_availability", return_value=(True, "Available and ready for registration.")):
        with patch.object(QMessageBox, "information"):
            dialog._save_settings()
    assert saved_config["hotkey"] == "F9"
    assert saved_config["hotkey_mode"] == "push_to_talk"
    print("[10] F9 saved as the user-selected dictation shortcut.")

    # Opt-in privacy toggles default to False and persist cleanly when enabled
    assert dialog.chk_save_history.isChecked() is False
    assert dialog.chk_user_transforms.isChecked() is False
    dialog.chk_save_history.setChecked(True)
    dialog.chk_user_transforms.setChecked(True)
    with patch.object(Win32HotkeyService, "test_hotkey_availability", return_value=(True, "Available and ready for registration.")):
        with patch.object(QMessageBox, "information"):
            dialog._save_settings()
    assert saved_config.get("save_history_text") is True
    assert saved_config.get("user_transforms_enabled") is True
    print("[11] Privacy toggles (save_history_text, user_transforms_enabled) verified.")

    # Cancel download wiring pauses active worker gracefully
    cancel_state = {"called": False}

    class _DummyDownloadWorker:
        def isRunning(self):
            return True

        def cancel(self):
            cancel_state["called"] = True

    dialog._download_worker = _DummyDownloadWorker()
    dialog.btn_cancel_download.setVisible(True)
    dialog.btn_cancel_download.setEnabled(True)
    dialog._cancel_model_download()
    assert cancel_state["called"] is True
    assert dialog.btn_cancel_download.isEnabled() is False
    assert "Cancelling" in dialog.lbl_download_status.text()
    dialog._on_download_finished(False, "Download cancelled by user", "")
    assert "Download paused" in dialog.lbl_download_status.text()
    assert dialog.btn_cancel_download.isVisible() is False
    dialog._download_worker = None
    print("[12] Download cancel button & pause state verified.")

    # Accessibility metadata on primary controls
    for ctrl in (
        dialog.combo_mic,
        dialog.combo_lang,
        dialog.combo_model,
        dialog.combo_word_search,
        dialog.combo_shortcut,
        dialog.chk_save_history,
        dialog.chk_user_transforms,
        dialog.btn_save,
        dialog.btn_close,
        dialog.btn_cancel_download,
    ):
        assert ctrl.accessibleName().strip(), f"Missing accessibleName on {ctrl}"
    print("[13] Accessible names on primary SettingsDialog controls verified.")

    # Cleanup test personalization file if created
    test_p_path = PROJECT_ROOT / "config" / "test_personalization.json"
    if test_p_path.exists():
        test_p_path.unlink()

    print("\n[RESULT] SettingsDialog & Hotkey Inspector test PASSED 100%.")
    return True

if __name__ == "__main__":
    success = test_settings_dialog_components()
    sys.exit(0 if success else 1)
