"""
Feature 28: FlowPilot Settings & Personalization Dialog
Allows configuring:
1. General Settings: STT model size, Writing Tone mode, Global Hotkeys, Audio Ducking, and Audio Cues.
2. Multilingual: Primary language selection from LanguageRegistry with native scripts and auto-detect.
3. Personalization: Custom Dictionary (technical glossary, domain terms, phonetic aliases) and Voice Snippets.
4. Dictation History: Live searchable log with copy and clear actions.
"""

from typing import Dict, Any, Callable, Optional
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTabWidget, QWidget,
    QLabel, QComboBox, QCheckBox, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QMessageBox, QLineEdit,
    QTextEdit, QFileDialog, QSplitter, QRadioButton, QButtonGroup, QScrollArea,
    QSizePolicy, QProgressBar
)
from PySide6.QtCore import Qt, QObject, Signal
from PySide6.QtGui import QFont
import pyperclip
import json
import logging

logger = logging.getLogger("FlowPilot.SettingsDialog")


class _UpdateResultRelay(QObject):
    """Carries update-check results from the worker thread to the Qt GUI thread."""
    result_ready = Signal(dict)

from engine.stt_engine import ACCURACY_MODEL
from engine.parakeet_engine import PARAKEET_MODEL_ID

PARAKEET_LABEL = f"{PARAKEET_MODEL_ID} — English only, transcribes while you speak"
PARAKEET_DOWNLOAD_LABEL = "Download Parakeet English Model (731 MB)"
from engine.language_registry import LanguageRegistry
from engine.personalization import PersonalizationEngine
from engine.hotkey_service import Win32HotkeyService, parse_hotkey_string
from ui.workspace_style import workspace_style, label, harmonize_legacy_styles, guard_wheel_events

DEFAULT_IDLE_MIC_RELEASE_SEC = 60.0

# Settings this dialog writes, with the names shown when a save is only partly applied.
_SAVE_LABELS = {
    "hotkey": "Dictation shortcut",
    "hotkey_mode": "Shortcut mode",
    "hold_to_mute_enabled": "Hold-to-mute",
    "mute_hotkey": "Mute shortcut",
    "idle_mic_backoff_sec": "Keep microphone ready",
    "save_history_text": "Save dictation history",
    "user_transforms_enabled": "Local Python transforms",
    "local_model_size": "Speech model",
    "beam_size": "Whisper word search",
    "language": "Language",
    "active_tone_mode": "Writing style",
    "ducking_enabled": "Silence background audio",
    "sound_effects_enabled": "Chimes",
    "smart_pause_during_calls": "Smart Pause During Calls",
    "check_for_updates": "Update checks",
}
_SHORTCUT_SECTION_KEYS = ("hotkey", "hotkey_mode", "hold_to_mute_enabled", "mute_hotkey", "idle_mic_backoff_sec")


def _same_shortcut(a: Any, b: Any) -> bool:
    """Compare shortcuts by keys, so '<ctrl>+<shift>+<space>' equals 'Ctrl+Shift+Space'."""
    if a == b:
        return True
    if not a or not b:
        return False
    try:
        clean = lambda s: str(s).replace("<", "").replace(">", "").strip()  # noqa: E731
        return parse_hotkey_string(clean(a)) == parse_hotkey_string(clean(b))
    except ValueError:
        return False


def _same_setting(key: str, a: Any, b: Any) -> bool:
    if key in ("hotkey", "mute_hotkey"):
        return _same_shortcut(a, b)
    if key == "idle_mic_backoff_sec":
        try:
            return float(a or 0.0) == float(b or 0.0)
        except (TypeError, ValueError):
            return a == b
    return a == b

class SettingsDialog(QDialog):
    def __init__(
        self,
        config: Dict[str, Any],
        on_save: Callable[[Dict[str, Any]], None],
        personalization: Optional[PersonalizationEngine] = None,
        parent=None,
        embedded: bool = False,
    ):
        super().__init__(parent)
        self.embedded = embedded
        if embedded:
            self.setWindowFlags(Qt.Widget)
        self.config = dict(config)
        self._initial_config = dict(config)
        self.on_save = on_save
        self.personalization = personalization or PersonalizationEngine()
        self._active_download_size = "small"
        self.setWindowTitle("FlowPilot - Settings & Personalization")
        self.resize(900, 720)
        self.setMinimumSize(640, 480)
        self._init_ui()

    def _init_ui(self):
        self.setObjectName("WorkspacePage")
        theme = self.config.get("ui_theme", "sand")
        self.setStyleSheet(workspace_style(theme))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 22)
        layout.setSpacing(16)
        layout.addWidget(label("Settings", "title"))
        layout.addWidget(label("Your microphone, language and shortcuts. Tuned to the way you work."))

        self.tabs = QTabWidget(self)
        self.tabs.setMinimumWidth(0)
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        general_scroll = QScrollArea()
        general_scroll.setWidgetResizable(True)
        general_scroll.setMinimumWidth(0)
        general_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        general_scroll.setWidget(self._build_general_tab())
        self.tabs.addTab(general_scroll, "Dictation")
        words_scroll = QScrollArea()
        words_scroll.setWidgetResizable(True)
        words_scroll.setWidget(self._build_personalization_tab())
        self.tabs.addTab(words_scroll, "Words and snippets")
        self.tabs.addTab(self._build_history_tab(), "Legacy history")
        layout.addWidget(self.tabs, 1)

        footer = QVBoxLayout()
        footer.setSpacing(8)
        self.save_status = label("Dictation changes take effect when you save.")
        self.save_status.setWordWrap(True)
        self.save_status.setMinimumWidth(0)
        self.save_status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        footer.addWidget(self.save_status)
        actions = QHBoxLayout()
        actions.addStretch()
        self.btn_close = QPushButton("Cancel" if self.embedded else "Close", self)
        self.btn_close.setAccessibleName("Close settings")
        self.btn_close.clicked.connect(self.reject)
        actions.addWidget(self.btn_close)
        self.btn_save = QPushButton("Save changes", self)
        self.btn_save.setObjectName("primaryBtn")
        self.btn_save.setAccessibleName("Save settings changes")
        self.btn_save.clicked.connect(self._save_settings)
        actions.addWidget(self.btn_save)
        footer.addLayout(actions)
        layout.addLayout(footer)
        harmonize_legacy_styles(self, theme, include_root=False)
        guard_wheel_events(self)

    def reject(self):
        worker = getattr(self, "_download_worker", None)
        if worker is not None and worker.isRunning():
            worker.cancel()
        if self.embedded:
            self.rejected.emit()
        else:
            super().reject()

    def closeEvent(self, event):
        worker = getattr(self, "_download_worker", None)
        if worker is not None and worker.isRunning():
            worker.cancel()
        super().closeEvent(event)

    def _build_general_tab(self) -> QWidget:
        widget = QWidget()
        widget.setObjectName("WorkspacePage")
        vbox = QVBoxLayout(widget)
        vbox.setContentsMargins(20, 20, 20, 20)
        vbox.setSpacing(14)
        lbl_appearance = label("Workspace appearance", "section")
        vbox.addWidget(lbl_appearance)
        self.combo_ui_theme = QComboBox()
        self.combo_ui_theme.setAccessibleName("Workspace appearance theme")
        self.combo_ui_theme.addItem("Sand & Stone · warm light", "sand")
        self.combo_ui_theme.addItem("Obsidian · quiet dark", "obsidian")
        current_theme = self.config.get("ui_theme", "sand")
        self.combo_ui_theme.setCurrentIndex(max(0, self.combo_ui_theme.findData(current_theme)))
        lbl_appearance.setBuddy(self.combo_ui_theme)
        vbox.addWidget(self.combo_ui_theme)
        vbox.addWidget(label("The interface changes when you save. Your speech stays on this device."))
        vbox.addWidget(label("Speech & language", "section"))

        # STT Model
        lbl_model = QLabel("Speech model")
        vbox.addWidget(lbl_model)
        self.combo_model = QComboBox()
        self.combo_model.setAccessibleName("Speech model")
        lbl_model.setBuddy(self.combo_model)
        from engine.stt_engine import STTEngine
        has_small_w = STTEngine.is_model_available("small")
        has_med_w = STTEngine.is_model_available("medium")
        self.combo_model.addItems([
            "tiny — smallest model",
            "base — bundled model (default)",
            f"small — larger model{' (download required)' if not has_small_w else ' (installed)'}",
            f"medium — largest option{' (download required)' if not has_med_w else ' (installed)'}"
        ])
        self._add_accuracy_mode_option(STTEngine)
        self._add_parakeet_option(STTEngine)
        current_model = self.config.get("local_model_size", "base")
        for i in range(self.combo_model.count()):
            # Compare the model name before the dash: "tiny — smallest model" contains "small".
            if self.combo_model.itemText(i).split(" — ")[0] == current_model:
                self.combo_model.setCurrentIndex(i)
                break
        vbox.addWidget(self.combo_model)
        self._model_chosen_by_user = False
        self.combo_model.activated.connect(lambda _: setattr(self, "_model_chosen_by_user", True))
        vbox.addWidget(label("Larger models require local weights. Speed and accuracy depend on your language and hardware."))

        lbl_search = QLabel("Whisper word search")
        self.combo_word_search = QComboBox()
        self.combo_word_search.setAccessibleName("Whisper word search")
        lbl_search.setBuddy(self.combo_word_search)
        self.combo_word_search.addItem("Fast (default)", 1)
        self.combo_word_search.addItem("Thorough (slower)", 5)
        beam = self.config.get("beam_size", 1)
        if type(beam) is int and beam > 0 and self.combo_word_search.findData(beam) < 0:
            self.combo_word_search.addItem(f"Custom ({beam} alternatives)", beam)
        self.combo_word_search.setCurrentIndex(max(0, self.combo_word_search.findData(beam)))
        vbox.addWidget(lbl_search)
        vbox.addWidget(self.combo_word_search)

        # Input Audio Microphone
        lbl_mic = QLabel("Microphone")
        vbox.addWidget(lbl_mic)
        self.combo_mic = QComboBox()
        self.combo_mic.setAccessibleName("Microphone input device")
        lbl_mic.setBuddy(self.combo_mic)
        from ui.audio_input_picker import populate_audio_inputs
        populate_audio_inputs(self.combo_mic, self.config)
        vbox.addWidget(self.combo_mic)

        # Primary Language Selector (from LanguageRegistry)
        lbl_lang = QLabel("Dictation language")
        vbox.addWidget(lbl_lang)
        self.combo_lang = QComboBox()
        self.combo_lang.setAccessibleName("Dictation language")
        lbl_lang.setBuddy(self.combo_lang)
        languages = LanguageRegistry.list_supported_languages()
        cur_lang = self.config.get("language", "auto")
        selected_lang_idx = 0
        for idx, lang in enumerate(languages):
            status_suffix = " (Experimental)" if lang.get("quality_status") == "experimental" else ""
            display_str = f"{lang['name']} ({lang['native_name']}) [{lang['code']}]{status_suffix}"
            self.combo_lang.addItem(display_str, lang["code"])
            if lang["code"] == cur_lang:
                selected_lang_idx = idx
        self.combo_lang.setCurrentIndex(selected_lang_idx)
        vbox.addWidget(self.combo_lang)

        # Tamil Output Format selector (Native Tamil script vs Tanglish Latin transliteration)
        self.lbl_tamil_mode = QLabel("Tamil Output Format:")
        self.combo_tamil_mode = QComboBox()
        self.combo_tamil_mode.setAccessibleName("Tamil output script format")
        self.lbl_tamil_mode.setBuddy(self.combo_tamil_mode)
        self.combo_tamil_mode.addItem("Tamil script (தமிழ்)", "tamil")
        self.combo_tamil_mode.addItem("Tanglish transliteration (vanakkam)", "tanglish")
        cur_tamil_mode = self.config.get("tamil_script_mode", "tamil")
        for i in range(self.combo_tamil_mode.count()):
            if self.combo_tamil_mode.itemData(i) == cur_tamil_mode:
                self.combo_tamil_mode.setCurrentIndex(i)
                break
        self.lbl_tamil_mode.setVisible(False)
        self.combo_tamil_mode.setVisible(False)
        vbox.addWidget(self.lbl_tamil_mode)
        vbox.addWidget(self.combo_tamil_mode)
        self.lbl_model_guidance = QLabel()
        self.lbl_model_guidance.setWordWrap(True)
        vbox.addWidget(self.lbl_model_guidance)

        self.btn_download_tamil_specialist = QPushButton("Download Tamil Specialist Model — IndicConformer (131 MB)")
        self.btn_download_tamil_specialist.setStyleSheet(
            "background-color: #059669; color: white; font-weight: bold; padding: 6px 14px; border-radius: 6px; margin-top: 6px;"
        )
        self.btn_download_tamil_specialist.setVisible(False)
        self.btn_download_tamil_specialist.clicked.connect(lambda: self._start_model_download("indicconformer-ta"))
        vbox.addWidget(self.btn_download_tamil_specialist)

        self.btn_download_small = QPushButton("Download Multilingual Model (461 MB)")
        self.btn_download_small.setStyleSheet(
            "background-color: #2563EB; color: white; font-weight: bold; padding: 6px 14px; border-radius: 6px; margin-top: 6px;"
        )
        self.btn_download_small.setVisible(False)
        self.btn_download_small.clicked.connect(lambda: self._start_model_download("small"))
        vbox.addWidget(self.btn_download_small)

        self.btn_download_parakeet = QPushButton(PARAKEET_DOWNLOAD_LABEL)
        self.btn_download_parakeet.setStyleSheet(
            "background-color: #2563EB; color: white; font-weight: bold; padding: 6px 14px; border-radius: 6px; margin-top: 6px;"
        )
        self.btn_download_parakeet.setVisible(False)
        self.btn_download_parakeet.clicked.connect(lambda: self._start_model_download(PARAKEET_MODEL_ID))
        vbox.addWidget(self.btn_download_parakeet)

        self.progress_download_small = QProgressBar()
        self.progress_download_small.setRange(0, 100)
        self.progress_download_small.setValue(0)
        self.progress_download_small.setStyleSheet(
            "QProgressBar { background-color: #1E293B; border: 1px solid #334155; border-radius: 4px; height: 14px; text-align: center; color: white; font-size: 10px; }"
            "QProgressBar::chunk { background-color: #10B981; border-radius: 3px; }"
        )
        self.progress_download_small.setVisible(False)
        vbox.addWidget(self.progress_download_small)

        self.btn_cancel_download = QPushButton("Cancel Download")
        self.btn_cancel_download.setAccessibleName("Cancel model download")
        self.btn_cancel_download.setStyleSheet(
            "background-color: #991B1B; color: white; font-weight: bold; padding: 5px 12px; border-radius: 6px; margin-top: 4px;"
        )
        self.btn_cancel_download.setVisible(False)
        self.btn_cancel_download.clicked.connect(self._cancel_model_download)
        vbox.addWidget(self.btn_cancel_download)

        self.lbl_download_status = QLabel()
        self.lbl_download_status.setStyleSheet("font-size: 11px; color: #94A3B8; margin-top: 2px;")
        self.lbl_download_status.setVisible(False)
        vbox.addWidget(self.lbl_download_status)

        self.combo_lang.currentIndexChanged.connect(self._on_language_model_guidance)
        self.combo_model.currentIndexChanged.connect(self._on_language_model_guidance)
        self._on_language_model_guidance()

        # Tone / Format Style
        lbl_tone = QLabel("Writing & Transformation Mode:")
        vbox.addWidget(lbl_tone)
        self.combo_tone = QComboBox()
        self.combo_tone.setAccessibleName("Writing and transformation style")
        lbl_tone.setBuddy(self.combo_tone)
        self.tone_options = [
            ("developer", "Polished: Developer & Code Identifiers (camelCase, snake_case)"),
            ("professional", "Polished: Professional & Formal Grammar"),
            ("casual", "Polished: Natural & Casual Speech (Uncensored)"),
            ("email", "Polished: Email Structure with Greetings & Sign-offs"),
            ("concise", "Polished: Concise & Direct Phrasing"),
            ("verbatim", "Verbatim: 100% Unmodified Faithful Speech")
        ]
        for key, title in self.tone_options:
            self.combo_tone.addItem(title, key)
        cur_mode = self.config.get("active_tone_mode", "developer")
        for i, (key, _) in enumerate(self.tone_options):
            if key == cur_mode:
                self.combo_tone.setCurrentIndex(i)
                break
        vbox.addWidget(self.combo_tone)

        # Dictation Mode (Toggle vs Push-to-Talk)
        vbox.addSpacing(12)
        vbox.addWidget(label("Shortcut & recording", "section"))
        lbl_mode = QLabel("How you start and stop")
        vbox.addWidget(lbl_mode)
        
        mode_layout = QVBoxLayout()
        self.btn_group_mode = QButtonGroup(self)
        self.radio_toggle = QRadioButton("Toggle Mode (Press to start, press again to stop)")
        self.radio_toggle.setAccessibleName("Toggle dictation mode")
        self.radio_ptt = QRadioButton("Push-to-Talk (Hold to speak, release to stop)")
        self.radio_ptt.setAccessibleName("Push-to-Talk dictation mode")
        self.btn_group_mode.addButton(self.radio_toggle)
        self.btn_group_mode.addButton(self.radio_ptt)
        
        cur_mode = self.config.get("hotkey_mode", "toggle")
        if cur_mode == "push_to_talk":
            self.radio_ptt.setChecked(True)
        else:
            self.radio_toggle.setChecked(True)
            
        mode_layout.addWidget(self.radio_toggle)
        mode_layout.addWidget(self.radio_ptt)
        vbox.addLayout(mode_layout)

        # Optional temporary capture mute. A modifier shortcut is required so
        # normal Space typing is never intercepted globally on Windows.
        self.chk_hold_mute = QCheckBox("Enable hold-to-mute while dictating")
        self.chk_hold_mute.setAccessibleName("Enable hold-to-mute while dictating")
        self.chk_hold_mute.setChecked(self.config.get("hold_to_mute_enabled", False))
        vbox.addWidget(self.chk_hold_mute)
        mute_row = QHBoxLayout()
        lbl_mute = QLabel("Mute shortcut")
        mute_row.addWidget(lbl_mute)
        self.combo_mute_shortcut = QComboBox()
        self.combo_mute_shortcut.setAccessibleName("Mute shortcut")
        lbl_mute.setBuddy(self.combo_mute_shortcut)
        self.combo_mute_shortcut.setEditable(True)
        self.combo_mute_shortcut.addItems(["Ctrl+Space", "Ctrl+Alt+M", "Ctrl+Shift+M"])
        self.combo_mute_shortcut.setCurrentText(self.config.get("mute_hotkey", "Ctrl+Space"))
        mute_row.addWidget(self.combo_mute_shortcut, 1)
        vbox.addLayout(mute_row)
        vbox.addWidget(label("Hold the shortcut to pause capture without ending the session. Muted audio is not transcribed or saved.", "muted"))

        # Primary Shortcut Selector & Availability Check
        lbl_shortcut = QLabel("Primary Global Keyboard Shortcut:")
        vbox.addWidget(lbl_shortcut)

        hk_row = QHBoxLayout()
        self.combo_shortcut = QComboBox()
        self.combo_shortcut.setAccessibleName("Primary global keyboard shortcut")
        lbl_shortcut.setBuddy(self.combo_shortcut)
        self.combo_shortcut.setEditable(True)
        self.combo_shortcut.addItems([
            "F9",
            "Ctrl+Shift+Space",
            "F8",
            "Ctrl+Alt+Space",
            "Win+Alt+Space",
            "Ctrl+F9",
            "Ctrl+Alt+D"
        ])
        cur_hk = self.config.get("hotkey", "Ctrl+Shift+Space").replace("<", "").replace(">", "").strip()
        self.combo_shortcut.setCurrentText(cur_hk)
        hk_row.addWidget(self.combo_shortcut, 3)

        self.btn_test_hk = QPushButton("Test Availability")
        self.btn_test_hk.setAccessibleName("Test shortcut availability")
        self.btn_test_hk.setStyleSheet("background-color: #0369A1;")
        self.btn_test_hk.clicked.connect(self._test_current_hotkey)
        hk_row.addWidget(self.btn_test_hk, 1)
        vbox.addLayout(hk_row)

        self.lbl_hotkey_status = QLabel("")
        vbox.addWidget(self.lbl_hotkey_status)

        # Keep microphone ready (opt-in). Reuses idle_mic_backoff_sec: 0 keeps the stream open.
        release_sec = self._initial_release_seconds()
        self.chk_keep_mic_ready = QCheckBox("Keep microphone ready (capture words spoken as you press the shortcut)")
        self.chk_keep_mic_ready.setAccessibleName("Keep microphone ready")
        self.chk_keep_mic_ready.setAccessibleDescription("Keep the standby microphone stream open while FlowPilot runs")
        self.chk_keep_mic_ready.setChecked(release_sec <= 0)
        vbox.addWidget(self.chk_keep_mic_ready)
        release_after = int(release_sec) if release_sec > 0 else int(DEFAULT_IDLE_MIC_RELEASE_SEC)
        self.lbl_keep_mic_ready = label(
            "When on, FlowPilot keeps the selected microphone open while it runs, so the first words you say "
            "as you press the shortcut are captured. Windows shows the microphone as in use, and some Bluetooth "
            "headsets switch to call-quality audio while their microphone is open. Audio stays on this PC in a "
            "short memory buffer, and the microphone is released when you quit. "
            f"When off, FlowPilot releases an idle microphone after {release_after} seconds; after that, start "
            "speaking when the recording indicator appears.",
            "muted",
        )
        self.lbl_keep_mic_ready.setWordWrap(True)
        vbox.addWidget(self.lbl_keep_mic_ready)

        # Audio Ducking Checkbox
        self.chk_ducking = QCheckBox("Silence background music / video while dictating")
        self.chk_ducking.setAccessibleName("Silence background audio while dictating")
        self.chk_ducking.setChecked(self.config.get("ducking_enabled", True))
        vbox.addWidget(self.chk_ducking)

        # Audio Feedback Chimes Checkbox
        self.chk_sound = QCheckBox("Play audible chimes when dictation starts, stops, or cancels")
        self.chk_sound.setAccessibleName("Play audible chimes")
        self.chk_sound.setChecked(self.config.get("sound_effects_enabled", True))
        vbox.addWidget(self.chk_sound)

        # Smart Pause During Calls Checkbox
        self.chk_smart_pause = QCheckBox("Auto-pause dictation when Zoom/Teams/Discord/etc. is using the microphone (Smart Pause During Calls)")
        self.chk_smart_pause.setAccessibleName("Auto-pause dictation during calls")
        self.chk_smart_pause.setChecked(self.config.get("smart_pause_during_calls", True))
        self.chk_smart_pause.setToolTip("When enabled, FlowPilot detects active calls (Zoom, Teams, Discord, Meet, Slack, etc.) holding the microphone and automatically pauses dictation to prevent accidental transcription leaks.")
        vbox.addWidget(self.chk_smart_pause)

        # Hotkey safety banner
        lbl_hotkeys = QLabel(
            "Choose one dictation shortcut, such as F9, and select Toggle or Hold mode above. "
            "Only your chosen key will start dictation. FlowPilot reserves Ctrl+Alt+T for transforms, "
            "Ctrl+Alt+V (or Alt+Shift+Z) for Paste Last, and Alt+Shift+X for Copy Last. "
            "Test Availability checks whether Windows or another app already owns a shortcut."
        )
        lbl_hotkeys.setStyleSheet("color: #94A3B8; background: #0F172A; padding: 10px; border-radius: 6px; font-size: 11px; line-height: 1.4;")
        lbl_hotkeys.setWordWrap(True)
        vbox.addWidget(lbl_hotkeys)

        # Privacy & advanced section
        vbox.addSpacing(8)
        vbox.addWidget(label("Privacy & advanced", "section"))

        self.chk_save_history = QCheckBox("Save dictation history locally on this PC (opt-in)")
        self.chk_save_history.setAccessibleName("Save dictation history locally")
        self.chk_save_history.setAccessibleDescription("Opt in to storing dictation transcripts in the local History Vault")
        self.chk_save_history.setChecked(bool(self.config.get("save_history_text", False)))
        vbox.addWidget(self.chk_save_history)
        lbl_save_hist_desc = label(
            "Off by default for privacy. When enabled, transcripts and metrics stay strictly local on this PC and are never sent to external servers.",
            "muted",
        )
        lbl_save_hist_desc.setWordWrap(True)
        vbox.addWidget(lbl_save_hist_desc)

        self.chk_user_transforms = QCheckBox("Enable local Python transforms (~/.flowpilot/transforms.py)")
        self.chk_user_transforms.setAccessibleName("Enable local Python transforms")
        self.chk_user_transforms.setAccessibleDescription("Run user-authored local formatting hooks with a 3 second deadline and FactGuard check")
        self.chk_user_transforms.setChecked(bool(self.config.get("user_transforms_enabled", False)))
        vbox.addWidget(self.chk_user_transforms)
        lbl_transforms_desc = label(
            "Off by default. Runs your own local Python transforms after formatting with a 3-second timeout and FactGuard protection on numbers and negations.",
            "muted",
        )
        lbl_transforms_desc.setWordWrap(True)
        vbox.addWidget(lbl_transforms_desc)

        # Software Updates Section
        update_group = QWidget()
        update_layout = QVBoxLayout(update_group)
        update_layout.setContentsMargins(12, 12, 12, 12)
        update_layout.setSpacing(8)
        update_group.setStyleSheet("background: #0F172A; border-radius: 6px;")

        update_header = QHBoxLayout()
        lbl_update_title = QLabel("Software Updates")
        lbl_update_title.setStyleSheet("font-weight: bold; color: #38BDF8; font-size: 12px;")
        update_header.addWidget(lbl_update_title)

        self.btn_check_updates = QPushButton("Check for Updates")
        self.btn_check_updates.setAccessibleName("Check for updates")
        self.btn_check_updates.setStyleSheet("padding: 4px 12px; background: #2563EB; color: white; border-radius: 4px; font-weight: bold;")
        self.btn_check_updates.clicked.connect(self._on_check_updates_clicked)
        update_header.addWidget(self.btn_check_updates)
        update_layout.addLayout(update_header)

        from engine import __version__
        self.lbl_update_status = QLabel(f"Current version: v{__version__}")
        self.lbl_update_status.setStyleSheet("color: #94A3B8; font-size: 11px;")
        update_layout.addWidget(self.lbl_update_status)

        self.chk_auto_update = QCheckBox("Automatically check for new releases on startup (idle only)")
        self.chk_auto_update.setAccessibleName("Automatically check for updates on startup")
        self.chk_auto_update.setChecked(self.config.get("check_for_updates", True))
        update_layout.addWidget(self.chk_auto_update)

        vbox.addWidget(update_group)

        vbox.addStretch()
        return widget

    def _build_personalization_tab(self) -> QWidget:
        widget = QWidget()
        widget.setObjectName("WorkspacePage")
        vbox = QVBoxLayout(widget)
        vbox.setContentsMargins(16, 16, 16, 16)
        vbox.setSpacing(12)
        vbox.addWidget(label("Dictionary and snippet edits are saved immediately. Use their dedicated workspace pages for advanced options."))

        # --- SECTION 1: PERSONAL DICTIONARY ---
        lbl_dict = QLabel("Custom Vocabulary & Phonetic Aliases (Biases Whisper & Enforces Casing):")
        lbl_dict.setStyleSheet("font-weight: bold; color: #38BDF8;")
        vbox.addWidget(lbl_dict)

        self.table_dict = QTableWidget()
        self.table_dict.setColumnCount(2)
        self.table_dict.setHorizontalHeaderLabels(["Target Term (Canonical)", "Phonetic Alias / Trigger"])
        self.table_dict.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table_dict.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_dict.setSelectionBehavior(QTableWidget.SelectRows)
        self.table_dict.setFixedHeight(190)
        vbox.addWidget(self.table_dict)

        dict_row = QHBoxLayout()
        self.edit_term = QLineEdit()
        self.edit_term.setPlaceholderText("Canonical term (e.g., FlowPilot)")
        dict_row.addWidget(self.edit_term)

        self.edit_alias = QLineEdit()
        self.edit_alias.setPlaceholderText("Spoken alias (e.g., flow pilot)")
        dict_row.addWidget(self.edit_alias)

        btn_add_term = QPushButton("Add / Update Term")
        btn_add_term.clicked.connect(self._add_dict_term)
        dict_row.addWidget(btn_add_term)

        btn_del_term = QPushButton("Delete")
        btn_del_term.setStyleSheet("background-color: #991B1B;")
        btn_del_term.clicked.connect(self._delete_dict_term)
        dict_row.addWidget(btn_del_term)

        vbox.addLayout(dict_row)

        # --- SECTION 2: VOICE SNIPPETS ---
        lbl_snip = QLabel("Voice Snippets (Spoken Triggers Expanded Automatically):")
        lbl_snip.setStyleSheet("font-weight: bold; color: #38BDF8; margin-top: 8px;")
        vbox.addWidget(lbl_snip)

        self.table_snip = QTableWidget()
        self.table_snip.setColumnCount(2)
        self.table_snip.setHorizontalHeaderLabels(["Spoken Trigger Phrase", "Expanded Template / Text"])
        self.table_snip.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table_snip.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_snip.setSelectionBehavior(QTableWidget.SelectRows)
        self.table_snip.setFixedHeight(190)
        vbox.addWidget(self.table_snip)

        snip_row = QHBoxLayout()
        self.edit_trigger = QLineEdit()
        self.edit_trigger.setPlaceholderText("Spoken trigger (e.g., insert my calendly)")
        snip_row.addWidget(self.edit_trigger)

        self.edit_expansion = QLineEdit()
        self.edit_expansion.setPlaceholderText("Expansion (e.g., https://calendly.com/me)")
        snip_row.addWidget(self.edit_expansion)

        btn_add_snip = QPushButton("Add Snippet")
        btn_add_snip.clicked.connect(self._add_snippet)
        snip_row.addWidget(btn_add_snip)

        btn_del_snip = QPushButton("Delete")
        btn_del_snip.setStyleSheet("background-color: #991B1B;")
        btn_del_snip.clicked.connect(self._delete_snippet)
        snip_row.addWidget(btn_del_snip)

        vbox.addLayout(snip_row)

        # --- IMPORT / EXPORT ROW ---
        io_row = QHBoxLayout()
        io_row.addStretch()

        btn_export = QPushButton("Export JSON (Share with Team)")
        btn_export.setStyleSheet("background-color: #047857;")
        btn_export.clicked.connect(self._export_personalization)
        io_row.addWidget(btn_export)

        btn_import = QPushButton("Import JSON")
        btn_import.setStyleSheet("background-color: #0D9488;")
        btn_import.clicked.connect(self._import_personalization)
        io_row.addWidget(btn_import)

        vbox.addLayout(io_row)

        self._populate_personalization()
        return widget

    def _build_history_tab(self) -> QWidget:
        widget = QWidget()
        vbox = QVBoxLayout(widget)
        vbox.setContentsMargins(12, 12, 12, 12)
        vbox.addWidget(label("Older profile history only. For the current dictation vault, use History & audio in the workspace."))

        self.table = QTableWidget()
        self.table.setColumnCount(4)
        self.table.setHorizontalHeaderLabels(["Time", "Target App", "Duration", "Transcribed Text"])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        vbox.addWidget(self.table)

        btn_row = QHBoxLayout()
        btn_copy = QPushButton("Copy Selected Text")
        btn_copy.clicked.connect(self._copy_selected_history)
        btn_row.addWidget(btn_copy)

        btn_clear = QPushButton("Clear History")
        btn_clear.setStyleSheet("background-color: #991B1B;")
        btn_clear.clicked.connect(self._clear_history)
        btn_row.addWidget(btn_clear)

        vbox.addLayout(btn_row)
        self._populate_history()
        return widget

    # --- PERSONALIZATION HELPERS ---

    def _populate_personalization(self):
        # Dictionary
        dict_items = self.personalization.dictionary
        self.table_dict.setRowCount(len(dict_items))
        for r, item in enumerate(dict_items):
            self.table_dict.setItem(r, 0, QTableWidgetItem(item.get("term", "")))
            aliases = item.get("aliases") or ([item["alias"]] if item.get("alias") else [])
            self.table_dict.setItem(r, 1, QTableWidgetItem(", ".join(aliases)))

        # Snippets
        snippets = self.personalization.snippets
        self.table_snip.setRowCount(len(snippets))
        for r, item in enumerate(snippets):
            self.table_snip.setItem(r, 0, QTableWidgetItem(item.get("trigger", "")))
            self.table_snip.setItem(r, 1, QTableWidgetItem(item.get("expansion", "")))

    def _add_dict_term(self):
        term = self.edit_term.text().strip()
        alias = self.edit_alias.text().strip()
        if not term:
            QMessageBox.warning(self, "Invalid Term", "Please provide a valid term.")
            return
        aliases = [a.strip() for a in alias.split(",") if a.strip()] if alias else []
        self.personalization.add_term(term, alias=aliases[0] if aliases else "", aliases=aliases)
        self.edit_term.clear()
        self.edit_alias.clear()
        self._populate_personalization()

    def _delete_dict_term(self):
        sel = self.table_dict.selectedItems()
        if sel:
            row = sel[0].row()
            term_item = self.table_dict.item(row, 0)
            if term_item:
                self.personalization.remove_term(term_item.text())
                self._populate_personalization()

    def _add_snippet(self):
        trigger = self.edit_trigger.text().strip()
        expansion = self.edit_expansion.text().strip()
        if not trigger or not expansion:
            QMessageBox.warning(self, "Invalid Snippet", "Please provide both trigger and expansion.")
            return
        self.personalization.add_snippet(trigger, expansion)
        self.edit_trigger.clear()
        self.edit_expansion.clear()
        self._populate_personalization()

    def _delete_snippet(self):
        sel = self.table_snip.selectedItems()
        if sel:
            row = sel[0].row()
            trig_item = self.table_snip.item(row, 0)
            if trig_item:
                self.personalization.remove_snippet(trig_item.text())
                self._populate_personalization()

    def _export_personalization(self):
        json_data = self.personalization.export_json()
        path, _ = QFileDialog.getSaveFileName(self, "Export Dictionary & Snippets", "flowpilot_personalization.json", "JSON Files (*.json)")
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(json_data)
                QMessageBox.information(self, "Export Successful", f"Saved configuration to:\n{path}")
            except Exception as e:
                QMessageBox.critical(self, "Export Error", f"Failed to save file: {e}")

    def _import_personalization(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import Dictionary & Snippets", "", "JSON Files (*.json)")
        if path:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    content = f.read()
                success = self.personalization.import_json(content, merge=True)
                if success:
                    self._populate_personalization()
                    QMessageBox.information(self, "Import Successful", "Dictionary and snippets imported successfully!")
                else:
                    QMessageBox.critical(self, "Import Error", "Failed to parse JSON file.")
            except Exception as e:
                QMessageBox.critical(self, "Import Error", f"Error reading file: {e}")

    # --- HISTORY HELPERS ---

    def _populate_history(self):
        history = self.config.get("history", [])
        self.table.setRowCount(len(history))
        for row, entry in enumerate(history):
            self.table.setItem(row, 0, QTableWidgetItem(entry.get("timestamp", "")))
            self.table.setItem(row, 1, QTableWidgetItem(entry.get("target_app", "")))
            self.table.setItem(row, 2, QTableWidgetItem(f"{entry.get('duration_sec', 0)}s"))
            self.table.setItem(row, 3, QTableWidgetItem(entry.get("formatted_text", entry.get("raw_text", ""))))

    def _copy_selected_history(self):
        sel = self.table.selectedItems()
        if sel:
            row = sel[0].row()
            text_item = self.table.item(row, 3)
            if text_item:
                pyperclip.copy(text_item.text())
                QMessageBox.information(self, "Copied", "Dictation text copied to clipboard!")

    def _clear_history(self):
        self.config["history"] = []
        self._populate_history()
        self.on_save(self.config)

    def _initial_release_seconds(self) -> float:
        try:
            return float(self._initial_config.get("idle_mic_backoff_sec", DEFAULT_IDLE_MIC_RELEASE_SEC) or 0.0)
        except (TypeError, ValueError):
            return DEFAULT_IDLE_MIC_RELEASE_SEC

    def _report_unapplied_save(self, requested: Dict[str, Any]) -> None:
        """Tell the user exactly which requested settings FlowPilot did not apply.

        Reads the saved configuration back, so the message and the shortcut controls reflect
        what FlowPilot is actually using after a refusal or a shortcut rollback.
        """
        from engine.config import load_config
        applied = load_config()
        changed = [k for k in _SAVE_LABELS
                   if k in requested and not _same_setting(k, requested.get(k), self._initial_config.get(k))]
        not_applied = [k for k in changed if not _same_setting(k, requested.get(k), applied.get(k))]
        applied_changes = [k for k in changed if k not in not_applied]

        def describe(key: str) -> str:
            name = _SAVE_LABELS[key]
            if key in ("hotkey", "mute_hotkey"):
                return f"{name} {requested.get(key)} (FlowPilot is still using {applied.get(key)})"
            return name

        details = "; ".join(describe(k) for k in not_applied) or "the selected shortcut"
        if applied_changes:
            message = (f"Not applied: {details}. Your other changes were saved. "
                       "The shortcut settings now show what FlowPilot is using.")
            for key in _SHORTCUT_SECTION_KEYS:
                if key in applied:
                    self.config[key] = applied[key]
                    self._initial_config[key] = applied[key]
            for key in applied_changes:
                self._initial_config[key] = applied.get(key)
            self._refresh_shortcut_controls(applied)
        else:
            message = f"Nothing was saved because FlowPilot could not apply: {details}. Choose another key and save again."
        QMessageBox.warning(self, "Settings Not Applied", message)

    def _refresh_shortcut_controls(self, applied: Dict[str, Any]) -> None:
        self.combo_shortcut.setCurrentText(
            str(applied.get("hotkey", "Ctrl+Shift+Space")).replace("<", "").replace(">", "").strip())
        if applied.get("hotkey_mode", "toggle") == "push_to_talk":
            self.radio_ptt.setChecked(True)
        else:
            self.radio_toggle.setChecked(True)
        self.chk_hold_mute.setChecked(bool(applied.get("hold_to_mute_enabled", False)))
        self.combo_mute_shortcut.setCurrentText(str(applied.get("mute_hotkey", "Ctrl+Space")))
        try:
            keep_ready = float(applied.get("idle_mic_backoff_sec", DEFAULT_IDLE_MIC_RELEASE_SEC) or 0.0) <= 0
        except (TypeError, ValueError):
            keep_ready = False
        self.chk_keep_mic_ready.setChecked(keep_ready)

    def _test_current_hotkey(self):
        hk = self.combo_shortcut.currentText().strip()
        if not hk:
            self.lbl_hotkey_status.setStyleSheet("color: #EF4444; font-size: 12px;")
            self.lbl_hotkey_status.setText("Please enter or select a hotkey to test.")
            return False
        cur_hk = self.config.get("hotkey", "")
        avail, msg = Win32HotkeyService.test_hotkey_availability(hk, currently_active_hotkey=cur_hk)
        if avail:
            self.lbl_hotkey_status.setStyleSheet("color: #10B981; font-weight: bold; font-size: 12px;")
            self.lbl_hotkey_status.setText(f"[AVAILABLE] {msg}")
        else:
            self.lbl_hotkey_status.setStyleSheet("color: #EF4444; font-weight: bold; font-size: 12px;")
            self.lbl_hotkey_status.setText(f"[CONFLICT/INVALID] {msg}")
        return avail

    def _on_language_model_guidance(self, *_args):
        """Make specialist and multilingual model provisioning visible and one step away."""
        language = self.combo_lang.currentData()
        is_tamil = (language == "ta")
        if hasattr(self, "lbl_tamil_mode") and hasattr(self, "combo_tamil_mode"):
            self.lbl_tamil_mode.setVisible(is_tamil)
            self.combo_tamil_mode.setVisible(is_tamil)

        worker = getattr(self, "_download_worker", None)
        is_downloading = bool(worker is not None and worker.isRunning())

        if language not in ("hi", "ta", "ml", "pl"):
            from engine.stt_engine import STTEngine
            selected_small = self.combo_model.currentText().startswith("small")
            needs_download = selected_small and not STTEngine.is_model_available("small")
            selected_parakeet = self.combo_model.currentText().startswith(PARAKEET_MODEL_ID)
            needs_parakeet = selected_parakeet and not STTEngine.is_model_available(PARAKEET_MODEL_ID)
            if hasattr(self, "btn_download_parakeet"):
                self.btn_download_parakeet.setVisible(needs_parakeet or (
                    is_downloading and self._active_download_size == PARAKEET_MODEL_ID))
            if needs_parakeet:
                self.lbl_model_guidance.setText("Download the Parakeet English model below before saving this selection.")
            elif selected_parakeet and language != "en":
                self.lbl_model_guidance.setText("Parakeet transcribes English only; other languages use the base model.")
            elif needs_download:
                self.lbl_model_guidance.setText("Download the small model below before saving this selection.")
            elif language == "en":
                self.lbl_model_guidance.setText("For English accuracy, try the small model with Thorough word search.")
            else:
                self.lbl_model_guidance.setText("")
            if hasattr(self, "btn_download_tamil_specialist"):
                self.btn_download_tamil_specialist.setVisible(False)
            if hasattr(self, "btn_download_small"):
                self.btn_download_small.setVisible(needs_download or is_downloading)
            if not is_downloading:
                if hasattr(self, "progress_download_small"):
                    self.progress_download_small.setVisible(False)
                if hasattr(self, "lbl_download_status"):
                    self.lbl_download_status.setVisible(False)
            return

        if (language != self.config.get("language") and not self._model_chosen_by_user
                and self.combo_model.currentText().startswith("base")):
            for index in range(self.combo_model.count()):
                if self.combo_model.itemText(index).startswith("small"):
                    self.combo_model.setCurrentIndex(index)
                    break

        selected_small = self.combo_model.currentText().startswith("small")
        import os
        from engine.stt_engine import STTEngine
        small_path = STTEngine.resolve_model_path("small")
        has_small = bool(small_path and os.path.isfile(os.path.join(small_path, "model.bin")))

        if is_tamil:
            has_tamil_specialist = False
            try:
                from engine.onnx_asr.harness import get_specialist_harness
                has_tamil_specialist = get_specialist_harness().is_available("ta")
            except Exception:
                has_tamil_specialist = False

            if hasattr(self, "btn_download_tamil_specialist"):
                self.btn_download_tamil_specialist.setVisible(not has_tamil_specialist)
            if hasattr(self, "btn_download_small"):
                self.btn_download_small.setVisible(not has_small)

            if has_tamil_specialist:
                self.lbl_model_guidance.setText(
                    "✓ Tamil Specialist ASR (IndicConformer, 131 MB) installed and active for native Tamil & Tanglish. "
                    "This language is experimental; test your own speech before relying on it."
                )
            elif selected_small and has_small:
                self.lbl_model_guidance.setText(
                    "✓ Local small model file found, and the Tamil Specialist ASR (IndicConformer, 131 MB) is available below for 4× faster, higher-accuracy Tamil & Tanglish. "
                    "This language is experimental; test your own speech before relying on it."
                )
            else:
                self.lbl_model_guidance.setText(
                    "Tamil Specialist ASR (IndicConformer, 131 MB) is not yet installed. Click 'Download Tamil Specialist Model' below for accurate offline Tamil & Tanglish dictation. "
                    "This language is experimental; test your own speech before relying on it."
                )
            self.lbl_model_guidance.setStyleSheet("font-size: 11px; color: #F59E0B;")
            if has_tamil_specialist and has_small and not is_downloading:
                if hasattr(self, "progress_download_small"):
                    self.progress_download_small.setVisible(False)
                if hasattr(self, "lbl_download_status"):
                    self.lbl_download_status.setVisible(False)
            return

        if hasattr(self, "btn_download_tamil_specialist"):
            self.btn_download_tamil_specialist.setVisible(False)

        if language == "pl":
            if selected_small and has_small:
                self.lbl_model_guidance.setText(
                    "✓ Local small model file found and selected for Polish diacritic accuracy."
                )
                self.lbl_model_guidance.setStyleSheet("font-size: 11px; color: #10B981;")
                if hasattr(self, "btn_download_small"):
                    self.btn_download_small.setVisible(False)
                if not is_downloading:
                    if hasattr(self, "progress_download_small"):
                        self.progress_download_small.setVisible(False)
                    if hasattr(self, "lbl_download_status"):
                        self.lbl_download_status.setVisible(False)
            else:
                self.lbl_model_guidance.setText(
                    "Polish accuracy is much stronger with the multilingual small model (18% WER vs ~50% on bundled base). "
                    "Select small above and download the 461 MB weights if not yet installed."
                )
                self.lbl_model_guidance.setStyleSheet("font-size: 11px; color: #F59E0B;")
                if hasattr(self, "btn_download_small"):
                    self.btn_download_small.setVisible(not has_small)
            return

        if selected_small:
            if has_small:
                self.lbl_model_guidance.setText(
                    "✓ Local small model file found. The small model is selected for this language. This language is experimental; test your own speech before relying on it."
                )
                self.lbl_model_guidance.setStyleSheet("font-size: 11px; color: #F59E0B;")
                if hasattr(self, "btn_download_small"):
                    self.btn_download_small.setVisible(False)
                if not is_downloading:
                    if hasattr(self, "progress_download_small"):
                        self.progress_download_small.setVisible(False)
                    if hasattr(self, "lbl_download_status"):
                        self.lbl_download_status.setVisible(False)
            else:
                self.lbl_model_guidance.setText(
                    "Local small model file was not found. Download or install the model before relying on this language. This language is experimental; test your own speech before relying on it."
                )
                self.lbl_model_guidance.setStyleSheet("font-size: 11px; color: #F59E0B;")
                if hasattr(self, "btn_download_small"):
                    self.btn_download_small.setVisible(True)
        else:
            self.lbl_model_guidance.setText(
                "The small model (optional download) is recommended for Hindi, Tamil, and Malayalam. "
                "Select small above; these languages are experimental and need your own voice check."
            )
            self.lbl_model_guidance.setStyleSheet("font-size: 11px; color: #F59E0B;")
            if hasattr(self, "btn_download_small"):
                self.btn_download_small.setVisible(not has_small)

    def _start_model_download(self, target_size: str = "small"):
        try:
            from engine.model_downloader import ModelDownloadWorker
        except ImportError:
            ModelDownloadWorker = None

        if not ModelDownloadWorker:
            QMessageBox.warning(self, "Download Unavailable", "Background download worker is unavailable.")
            return

        if not isinstance(target_size, str):
            target_size = "small"
        self._active_download_size = target_size

        if hasattr(self, "btn_download_tamil_specialist"):
            self.btn_download_tamil_specialist.setEnabled(False)
        self.btn_download_small.setEnabled(False)

        if hasattr(self, "btn_download_parakeet"):
            self.btn_download_parakeet.setEnabled(False)
        if target_size == "indicconformer-ta":
            self.btn_download_tamil_specialist.setText("Downloading Tamil Specialist (131 MB)...")
            status_msg = "Connecting to FlowPilot GitHub release (models-v1)..."
        elif target_size == PARAKEET_MODEL_ID:
            self.btn_download_parakeet.setText("Downloading Parakeet English model...")
            status_msg = "Connecting to Hugging Face model repository..."
        else:
            self.btn_download_small.setText("Downloading model...")
            status_msg = "Connecting to Hugging Face model repository..."

        self.progress_download_small.setVisible(True)
        self.progress_download_small.setValue(0)
        if hasattr(self, "btn_cancel_download"):
            self.btn_cancel_download.setVisible(True)
            self.btn_cancel_download.setEnabled(True)
        self.lbl_download_status.setStyleSheet("font-size: 11px; color: #94A3B8; margin-top: 2px;")
        self.lbl_download_status.setVisible(True)
        self.lbl_download_status.setText(status_msg)

        self._download_worker = ModelDownloadWorker(size=target_size)
        self._download_worker.progress.connect(self._on_download_progress)
        self._download_worker.download_finished.connect(self._on_download_finished)
        self._download_worker.start()

    def _cancel_model_download(self):
        worker = getattr(self, "_download_worker", None)
        if worker is not None and worker.isRunning():
            worker.cancel()
            if hasattr(self, "btn_cancel_download"):
                self.btn_cancel_download.setEnabled(False)
            self.lbl_download_status.setText(
                "Cancelling download (partial progress will be kept to resume later)..."
            )

    def _on_download_progress(self, pct, done, total, fname):
        self.progress_download_small.setValue(pct)
        mb_done = done / (1024 * 1024)
        mb_total = total / (1024 * 1024)
        self.lbl_download_status.setText(f"Downloading {fname}: {mb_done:.1f} MB / {mb_total:.1f} MB ({pct}%)")

    def _on_download_finished(self, success, message, dest):
        target_size = getattr(self, "_active_download_size", "small")
        if hasattr(self, "btn_download_tamil_specialist"):
            self.btn_download_tamil_specialist.setEnabled(True)
            self.btn_download_tamil_specialist.setText("Download Tamil Specialist Model — IndicConformer (131 MB)")
        self.btn_download_small.setEnabled(True)
        self.btn_download_small.setText("Download Multilingual Model (461 MB)")
        if hasattr(self, "btn_download_parakeet"):
            self.btn_download_parakeet.setEnabled(True)
            self.btn_download_parakeet.setText(PARAKEET_DOWNLOAD_LABEL)
        if hasattr(self, "btn_cancel_download"):
            self.btn_cancel_download.setVisible(False)
            self.btn_cancel_download.setEnabled(True)

        if success:
            if target_size == PARAKEET_MODEL_ID:
                idx = self._parakeet_index()
                if idx >= 0:
                    self.combo_model.setItemText(idx, PARAKEET_LABEL + " (installed)")
            if target_size == "small":
                for i in range(self.combo_model.count()):
                    if self.combo_model.itemText(i).startswith("small"):
                        self.combo_model.setItemText(i, "small — larger model (installed)")
                        break
            self.progress_download_small.setVisible(False)
            self.lbl_download_status.setVisible(False)
            self._on_language_model_guidance()
        else:
            if target_size == "indicconformer-ta" and hasattr(self, "btn_download_tamil_specialist"):
                self.btn_download_tamil_specialist.setText("Retry Tamil Specialist Download (131 MB)")
            else:
                self.btn_download_small.setText("Retry Download")
            if "cancel" in (message or "").lower():
                self.lbl_download_status.setText("Download paused. Click Retry to resume from saved progress.")
                self.lbl_download_status.setStyleSheet("font-size: 11px; color: #F59E0B;")
            else:
                self.lbl_download_status.setText(f"Download error: {message}")
                self.lbl_download_status.setStyleSheet("font-size: 11px; color: #EF4444;")

    def _add_parakeet_option(self, stt_engine) -> None:
        """Offer Parakeet for English; disabled when its runtime is missing from this build."""
        from engine.parakeet_engine import runtime_available
        installed = stt_engine.is_model_available(PARAKEET_MODEL_ID)
        suffix = " (installed)" if installed else " (download required)"
        self.combo_model.addItem(PARAKEET_LABEL + suffix)
        idx = self.combo_model.count() - 1
        self.combo_model.setItemData(idx, (
            "NVIDIA Parakeet Unified EN 0.6B through transcribe.cpp. Runs on any GPU through Vulkan, "
            "or on the CPU, and transcribes while you speak. English only."), Qt.ToolTipRole)
        if not runtime_available():
            item = self.combo_model.model().item(idx)
            if item is not None:
                item.setEnabled(False)

    def _parakeet_index(self) -> int:
        for i in range(self.combo_model.count()):
            if self.combo_model.itemText(i).startswith(PARAKEET_MODEL_ID):
                return i
        return -1

    def _add_accuracy_mode_option(self, stt_engine) -> None:
        """Offer large-v3-turbo on the GPU; disabled, with the reason, until it can run."""
        installed = stt_engine.is_model_available(ACCURACY_MODEL)
        gpu = stt_engine.gpu_ready()
        self._accuracy_mode_ready = installed and gpu
        if self._accuracy_mode_ready:
            suffix, self._accuracy_mode_hint = " (installed)", (
                "Most accurate model, about 0.4 s per sentence on this NVIDIA GPU.")
        elif not gpu:
            suffix, self._accuracy_mode_hint = " (needs an NVIDIA GPU)", (
                "Accuracy mode runs only on an NVIDIA GPU with the CUDA 12 cuBLAS and cuDNN 9 "
                "runtime (system-wide, or in .flowpilot\\cuda-runtime in your user folder). "
                "Without one FlowPilot keeps the base model.")
        else:
            suffix, self._accuracy_mode_hint = " (model not installed)", (
                f"Put the faster-whisper-{ACCURACY_MODEL} model folder in .flowpilot\\models in your "
                "user folder to use accuracy mode.")
        self.combo_model.addItem(f"{ACCURACY_MODEL} — accuracy mode, NVIDIA GPU{suffix}")
        idx = self.combo_model.count() - 1
        self.combo_model.setItemData(idx, self._accuracy_mode_hint, Qt.ToolTipRole)
        item = self.combo_model.model().item(idx)
        if item is not None and not self._accuracy_mode_ready:
            item.setEnabled(False)

    # --- SAVE ---

    def _save_settings(self):
        if not self._test_current_hotkey():
            QMessageBox.warning(self, "Shortcut Unavailable", self.lbl_hotkey_status.text())
            return
        model_text = self.combo_model.currentText()
        if ACCURACY_MODEL in model_text and not self._accuracy_mode_ready:
            QMessageBox.warning(self, "Accuracy mode unavailable", self._accuracy_mode_hint)
            return
        if model_text.startswith(PARAKEET_MODEL_ID):
            from engine.parakeet_engine import runtime_available
            from engine.stt_engine import STTEngine
            if not runtime_available():
                QMessageBox.warning(self, "Parakeet unavailable", (
                    "This copy of FlowPilot cannot load the Parakeet runtime (transcribe.cpp). "
                    "Choose another speech model."))
                return
            if not STTEngine.is_model_available(PARAKEET_MODEL_ID):
                QMessageBox.warning(self, "Speech model required", "Download the Parakeet English model before saving.")
                return
        if (self._model_chosen_by_user and model_text.startswith("small")
                and self._initial_config.get("local_model_size") != "small"):
            from engine.stt_engine import STTEngine
            if not STTEngine.is_model_available("small"):
                QMessageBox.warning(self, "Speech model required", "Download the small model before saving.")
                return
        # Audio device selection (Feature 28)
        selected_mic = self.combo_mic.currentData()
        if isinstance(selected_mic, dict):
            self.config["audio_input_selection"] = selected_mic
            from engine.audio_devices import resolve_audio_input
            res = resolve_audio_input(selected_mic)
            self.config["audio_device_index"] = res.device_index
        else:
            self.config["audio_device_index"] = selected_mic
            from engine.audio_devices import build_device_selection
            self.config["audio_input_selection"] = build_device_selection(selected_mic)
        self.config["ui_theme"] = self.combo_ui_theme.currentData()
        self.config["beam_size"] = self.combo_word_search.currentData()
        if ACCURACY_MODEL in model_text:
            self.config["local_model_size"] = ACCURACY_MODEL
        elif model_text.startswith(PARAKEET_MODEL_ID):
            self.config["local_model_size"] = PARAKEET_MODEL_ID
        elif "tiny" in model_text:
            self.config["local_model_size"] = "tiny"
        elif "base" in model_text:
            self.config["local_model_size"] = "base"
        elif "small" in model_text:
            self.config["local_model_size"] = "small"
        elif "medium" in model_text:
            self.config["local_model_size"] = "medium"

        # Language code
        lang_idx = self.combo_lang.currentIndex()
        if lang_idx >= 0:
            self.config["language"] = self.combo_lang.itemData(lang_idx)

        # Tamil Output Format (Script vs Tanglish)
        if hasattr(self, "combo_tamil_mode"):
            self.config["tamil_script_mode"] = self.combo_tamil_mode.currentData() or "tamil"

        # Tone / Writing mode key
        idx = self.combo_tone.currentIndex()
        if 0 <= idx < len(self.tone_options):
            self.config["active_tone_mode"] = self.tone_options[idx][0]

        new_hotkey = self.combo_shortcut.currentText().strip()
        self.config["hotkey"] = new_hotkey
        # Choosing a new shortcut retires the legacy F9/Ctrl+Alt+Space aliases; an unchanged
        # shortcut keeps whatever alias policy the profile already has.
        if not _same_shortcut(new_hotkey, self._initial_config.get("hotkey", "Ctrl+Shift+Space")):
            self.config["hotkey_exclusive"] = True
        keep_ready = self.chk_keep_mic_ready.isChecked()
        initial_release = self._initial_release_seconds()
        if keep_ready != (initial_release <= 0):
            self.config["idle_mic_backoff_sec"] = (
                0.0 if keep_ready else (initial_release if initial_release > 0 else DEFAULT_IDLE_MIC_RELEASE_SEC)
            )
        self.config["hotkey_mode"] = "push_to_talk" if self.radio_ptt.isChecked() else "toggle"
        self.config["hold_to_mute_enabled"] = self.chk_hold_mute.isChecked()
        self.config["mute_hotkey"] = self.combo_mute_shortcut.currentText().strip()
        self.config["ducking_enabled"] = self.chk_ducking.isChecked()
        self.config["sound_effects_enabled"] = self.chk_sound.isChecked()
        self.config["smart_pause_during_calls"] = self.chk_smart_pause.isChecked()
        self.config["save_history_text"] = self.chk_save_history.isChecked()
        self.config["user_transforms_enabled"] = self.chk_user_transforms.isChecked()
        if hasattr(self, "chk_auto_update"):
            self.config["check_for_updates"] = self.chk_auto_update.isChecked()
        
        # Save personalization items
        self.personalization.save()
        
        requested = dict(self.config)
        if self.on_save(self.config) is False:
            self._report_unapplied_save(requested)
            return
        self._initial_config = dict(self.config)
        if self.embedded:
            self.save_status.setText("Settings saved and applied.")
        else:
            QMessageBox.information(self, "Saved", "FlowPilot settings and personalization updated successfully!")
            self.close()

    def _apply_update_result(self, res: dict):
        """Runs on the GUI thread (queued signal delivery)."""
        self.btn_check_updates.setEnabled(True)
        if res.get("update_available"):
            v = res.get("latest_version")
            url = res.get("release_url")
            self.lbl_update_status.setText(f"Update available: v{v}!\n{url}")
            self.lbl_update_status.setStyleSheet("color: #10B981; font-weight: bold; font-size: 11px;")
        elif res.get("error"):
            self.lbl_update_status.setText("Couldn't reach GitHub. Check your connection and try again.")
            self.lbl_update_status.setStyleSheet("color: #F59E0B; font-size: 11px;")
        else:
            from engine import __version__
            self.lbl_update_status.setText(f"FlowPilot is up to date (v{__version__}).")
            self.lbl_update_status.setStyleSheet("color: #94A3B8; font-size: 11px;")

    def _on_check_updates_clicked(self):
        try:
            from engine.update_checker import get_update_checker
            if getattr(self, "_update_relay", None) is None:
                self._update_relay = _UpdateResultRelay(self)
                self._update_relay.result_ready.connect(self._apply_update_result)
            self.lbl_update_status.setText("Checking GitHub for updates...")
            self.btn_check_updates.setEnabled(False)

            started = get_update_checker().check_for_updates_async(
                self.config, on_result=self._update_relay.result_ready.emit, force=True
            )
            if not started:
                self.btn_check_updates.setEnabled(True)
                self.lbl_update_status.setText(
                    "Update check didn't start (network checks are disabled here, or a check is already running)."
                )
                self.lbl_update_status.setStyleSheet("color: #F59E0B; font-size: 11px;")
        except Exception as e:
            self.btn_check_updates.setEnabled(True)
            self.lbl_update_status.setText(f"Check failed: {e}")
