"""
Feature 28: FlowPilot First-Run Local Setup Wizard
Five steps:
1. Microphone selection and live audio level test
2. Speech model: the included one, and the recommended English download
3. Primary language selection (LanguageRegistry integration)
4. Dictation shortcut and trigger mode
5. Practice dictation and paste recovery
"""

import os
import sys
import time
import logging

logger = logging.getLogger("FlowPilot.SetupWizard")
import threading
import numpy as np
from pathlib import Path
from typing import Optional, Callable

from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QProgressBar, QTextEdit, QFrame, QStackedWidget,
    QCheckBox, QMessageBox, QRadioButton, QButtonGroup
)
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QColor

from engine.config import load_config, save_config
from engine.language_registry import LanguageRegistry
from engine.stt_engine import STTEngine
from engine.hotkey_service import Win32HotkeyService
from ui.workspace_style import (
    guard_wheel_events, harmonize_legacy_styles, label, shortcut_text, surface, workspace_style,
)
from engine.parakeet_engine import PARAKEET_MODEL_ID

try:
    import sounddevice as sd
    HAS_SD = True
except ImportError:
    HAS_SD = False


#: Languages that need the multilingual small model instead of the included base model.
SMALL_MODEL_LANGUAGES = ("hi", "ta", "ml", "pl")


class SetupWizardDialog(QDialog):
    setup_completed = Signal(dict)
    #: A model download ended after the wizard closed: (config to apply or {}, message).
    background_model_result = Signal(dict, str)

    def __init__(self, parent=None, config: Optional[dict] = None):
        super().__init__(parent)
        self.setWindowTitle("FlowPilot — Local Readiness & Setup Wizard")
        self.setFixedSize(680, 560)
        self.setModal(True)
        self.config = config or load_config()

        self._mic_stream = None
        self._mic_testing = False
        self._current_level = 0.0
        self._wizard_download_size = "small"
        self._english_worker = None
        self._setup_finished = False

        self._init_styles()
        self._init_ui()
        harmonize_legacy_styles(self, self._theme, include_root=False)
        guard_wheel_events(self)

    def _init_styles(self):
        self._theme = self.config.get("ui_theme", "sand")
        self.setStyleSheet(workspace_style(self._theme))

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(28, 24, 28, 20)
        main_layout.setSpacing(16)

        # Header with branding & step indicator
        header_box = QHBoxLayout()
        title_box = QVBoxLayout()
        self.lbl_title = label("Welcome to FlowPilot", "title")
        self.lbl_subtitle = label("Set up dictation in five short steps.")
        title_box.addWidget(self.lbl_title)
        title_box.addWidget(self.lbl_subtitle)
        header_box.addLayout(title_box)

        header_box.addStretch()

        self.lbl_step_indicator = label("Step 1 of 5", "eyebrow")
        self.lbl_step_indicator.setWordWrap(False)
        header_box.addWidget(self.lbl_step_indicator, 0, Qt.AlignTop | Qt.AlignRight)
        main_layout.addLayout(header_box)

        # Wizard Pages Container
        self.stack = QStackedWidget(self)

        # Step 1: Microphone
        self.page_mic = self._build_mic_step()
        self.stack.addWidget(self.page_mic)

        # Step 2: Offline Model
        self.page_model = self._build_model_step()
        self.stack.addWidget(self.page_model)

        # Step 3: Language
        self.page_lang = self._build_language_step()
        self.stack.addWidget(self.page_lang)

        # Step 4: Dictation Hotkey Setup
        self.page_hotkey = self._build_hotkey_step()
        self.stack.addWidget(self.page_hotkey)

        # Step 5: Practice & Recovery
        self.page_trial = self._build_trial_step()
        self.stack.addWidget(self.page_trial)

        main_layout.addWidget(self.stack)

        # Bottom Navigation Controls
        btn_layout = QHBoxLayout()
        self.btn_back = QPushButton("← Back")
        self.btn_back.setObjectName("BtnSecondary")
        self.btn_back.clicked.connect(self._on_back)
        self.btn_back.setEnabled(False)

        self.btn_next = QPushButton("Next: Speech model →")
        self.btn_next.setObjectName("primaryBtn")
        self.btn_next.clicked.connect(self._on_next)

        btn_layout.addWidget(self.btn_back)
        btn_layout.addStretch()
        btn_layout.addWidget(self.btn_next)
        main_layout.addLayout(btn_layout)

        # Level meter update timer
        self.meter_timer = QTimer(self)
        self.meter_timer.setInterval(40)
        self.meter_timer.timeout.connect(self._update_meter)

    # --- Step 1: Microphone ---
    def _build_mic_step(self) -> QWidget:
        card, layout = surface()

        layout.addWidget(label("1. Choose and test your microphone", "section"))
        layout.addWidget(label("Your speech is processed on this PC and never uploaded."))
        layout.addWidget(QLabel("Microphone"))
        self.combo_mics = QComboBox()
        self._populate_mics()
        layout.addWidget(self.combo_mics)

        layout.addWidget(QLabel("Volume"))
        self.mic_progress = QProgressBar()
        self.mic_progress.setRange(0, 100)
        self.mic_progress.setValue(0)
        self.mic_progress.setTextVisible(False)
        self.mic_progress.setFixedHeight(14)
        layout.addWidget(self.mic_progress)

        self.btn_test_mic = QPushButton("Start microphone test")
        self.btn_test_mic.clicked.connect(self._toggle_mic_test)
        layout.addWidget(self.btn_test_mic, alignment=Qt.AlignLeft)

        self.lbl_mic_status = label("Start the test and say a few words.")
        layout.addWidget(self.lbl_mic_status)

        layout.addStretch()
        return card

    def _populate_mics(self):
        from ui.audio_input_picker import populate_audio_inputs
        populate_audio_inputs(self.combo_mics, self.config)

    def _toggle_mic_test(self):
        if self._mic_testing:
            self._stop_mic_test()
            self.lbl_mic_status.setText("Microphone test stopped.")
        elif self._start_mic_test():
            self.btn_test_mic.setText("Stop microphone test")
            self.lbl_mic_status.setText("Speak now. The bar should move with your voice.")

    def _start_mic_test(self) -> bool:
        if not HAS_SD:
            QMessageBox.warning(self, "No Sound Device", "sounddevice library is not available.")
            return False
        try:
            sel_data = self.combo_mics.currentData()
            if isinstance(sel_data, dict):
                from engine.audio_devices import resolve_audio_input
                res = resolve_audio_input(sel_data)
                dev_idx = res.device_index
                if dev_idx is not None and dev_idx < 0:
                    raise RuntimeError(res.error_message or "Select an available microphone.")
            else:
                dev_idx = sel_data
            def audio_cb(indata, frames, time_info, status):
                rms = np.sqrt(np.mean(indata**2))
                self._current_level = float(rms)

            self._mic_stream = self._open_test_stream(dev_idx, audio_cb)
            self._mic_stream.start()
            self._mic_testing = True
            self.meter_timer.start()
            return True
        except Exception as e:
            QMessageBox.critical(self, "Microphone Error", f"Could not access selected microphone:\n{e}")
            return False

    @staticmethod
    def _open_test_stream(device, callback):
        """Open the microphone the way dictation does: 16 kHz first, then its own format.

        Many built-in microphones accept only 48 kHz through WASAPI.
        """
        try:
            return sd.InputStream(samplerate=16000, channels=1, device=device, callback=callback)
        except Exception as first_error:
            try:
                info = sd.query_devices(device, "input")
                rate = int(info.get("default_samplerate") or 0)
                most = int(info.get("max_input_channels") or 1)
            except Exception:
                raise first_error
            for channels in dict.fromkeys((1, min(2, most))):
                try:
                    return sd.InputStream(samplerate=rate, channels=channels, device=device, callback=callback)
                except Exception:
                    continue
            raise first_error

    def _stop_mic_test(self):
        self._mic_testing = False
        self.btn_test_mic.setText("Start microphone test")
        self.meter_timer.stop()
        if self._mic_stream:
            try:
                self._mic_stream.stop()
                self._mic_stream.close()
            except Exception:
                pass
            self._mic_stream = None
        self.mic_progress.setValue(0)

    def _update_meter(self):
        # Scale RMS level (0.0 - 0.2) to percentage (0 - 100)
        scaled = min(100, int(self._current_level * 500))
        self.mic_progress.setValue(scaled)

    # --- Step 2: Offline STT Model ---
    def _build_model_step(self) -> QWidget:
        card, layout = surface()

        layout.addWidget(label("2. Speech model", "section"))
        layout.addWidget(label("FlowPilot turns speech into text on this PC. No account, API key or internet connection is needed to dictate."))

        base_path = STTEngine.resolve_model_path("base")
        base_found = os.path.isfile(os.path.join(base_path, "model.bin"))
        included, included_layout = surface("heroSurface")
        included_layout.setSpacing(6)
        included_layout.addWidget(QLabel("Included: Whisper base"))
        self.lbl_base_status = label(
            "✓ Ready. Works in many languages, on an NVIDIA GPU when there is one and on the processor otherwise."
            if base_found else "The included model file is missing. Reinstall FlowPilot to restore it.")
        self.lbl_base_status.setToolTip(base_path)
        included_layout.addWidget(self.lbl_base_status)
        layout.addWidget(included)

        self.english_box = self._build_english_offer()
        layout.addWidget(self.english_box)
        layout.addStretch()
        return card

    def _build_english_offer(self) -> QWidget:
        """The recommended English model, offered only where a graphics chip makes it fast."""
        from engine import parakeet_engine
        box, box_layout = surface("heroSurface")
        box_layout.setSpacing(6)
        box_layout.addWidget(QLabel("Recommended for English: Parakeet"))
        self.lbl_english_status = label("")
        box_layout.addWidget(self.lbl_english_status)

        row = QHBoxLayout()
        self.btn_download_english = QPushButton(f"Download ({parakeet_engine.MODEL_BYTES / 1e6:.0f} MB)")
        self.btn_download_english.clicked.connect(self._start_english_download)
        self.btn_cancel_english = QPushButton("Cancel")
        self.btn_cancel_english.clicked.connect(self._cancel_english_download)
        self.btn_cancel_english.setVisible(False)
        self.progress_english = QProgressBar()
        self.progress_english.setRange(0, 100)
        self.progress_english.setFixedHeight(14)
        self.progress_english.setTextVisible(False)
        self.progress_english.setVisible(False)
        row.addWidget(self.btn_download_english)
        row.addWidget(self.progress_english, 1)
        row.addWidget(self.btn_cancel_english)
        row.addStretch()
        box_layout.addLayout(row)

        installed = STTEngine.is_model_available(PARAKEET_MODEL_ID)
        self._show_english_installed(installed)
        box.setVisible(installed or parakeet_engine.gpu_available())
        return box

    def _show_english_installed(self, installed: bool) -> None:
        self.btn_download_english.setVisible(not installed)
        self.lbl_english_status.setText(
            "✓ Installed. FlowPilot uses it when your language is English." if installed else
            "About 40% fewer mistakes than the included model in our 20-clip English test, and the text appears sooner "
            "after you stop. You can go on with setup while it downloads. By NVIDIA, under the NVIDIA Open Model License.")

    def _start_english_download(self):
        from engine.model_downloader import ModelDownloadWorker
        self.btn_download_english.setVisible(False)
        self.progress_english.setValue(0)
        self.progress_english.setVisible(True)
        self.btn_cancel_english.setVisible(True)
        self.lbl_english_status.setText("Starting the download from Hugging Face…")
        self._english_worker = ModelDownloadWorker(size=PARAKEET_MODEL_ID)
        self._english_worker.progress.connect(self._on_english_progress)
        self._english_worker.download_finished.connect(self._on_english_finished)
        self._english_worker.start()

    def _cancel_english_download(self):
        if self._english_worker is not None:
            self._english_worker.cancel()
        self.lbl_english_status.setText("Stopping the download…")

    def _on_english_progress(self, pct, done, total, _name):
        self.progress_english.setValue(pct)
        self.lbl_english_status.setText(
            f"Downloading: {done / 1e6:.0f} of {total / 1e6:.0f} MB. You can go on with setup.")

    def _on_english_finished(self, success, message, _dest):
        self.progress_english.setVisible(False)
        self.btn_cancel_english.setVisible(False)
        if self._setup_finished:
            self._report_background_model(success, PARAKEET_MODEL_ID, ("en",))
            return
        self._show_english_installed(success)
        if not success:
            stopped = "cancel" in (message or "").lower()
            self.btn_download_english.setText("Resume download" if stopped else "Try again")
            self.lbl_english_status.setText(
                "Download stopped. What was downloaded is kept." if stopped else f"The download failed: {message}")

    def _report_background_model(self, success, size, languages):
        """A download outlived the wizard: switch to the model unless the user chose another."""
        if not success:
            self.background_model_result.emit({}, "The speech model download did not finish. Continue it in Settings.")
            return
        config = load_config()
        if config.get("language") in languages and config.get("local_model_size", "base") == "base":
            config["local_model_size"] = size
            self.background_model_result.emit(config, "The new speech model is installed and in use.")
        else:
            self.background_model_result.emit({}, "The new speech model is installed. Choose it in Settings.")

    # --- Step 3: Language Selection ---
    def _build_language_step(self) -> QWidget:
        card, layout = surface()

        layout.addWidget(label("3. Choose your language", "section"))
        layout.addWidget(label("The language you speak most of the time. You can change it later from the tray icon or in Settings."))
        layout.addWidget(QLabel("Spoken language"))
        self.combo_lang = QComboBox()
        for lang in LanguageRegistry.list_supported_languages():
            status_suffix = " (Experimental)" if lang.get("quality_status") == "experimental" else ""
            self.combo_lang.addItem(f"{lang['name']} ({lang['native_name']}){status_suffix}", lang['code'])

        current_lang = self.config.get("language", "auto")
        idx = self.combo_lang.findData(current_lang)
        if idx >= 0:
            self.combo_lang.setCurrentIndex(idx)
        layout.addWidget(self.combo_lang)
        self.lbl_language_model = QLabel()
        self.lbl_language_model.setWordWrap(True)
        layout.addWidget(self.lbl_language_model)

        self.btn_download_model = QPushButton("Download Multilingual Model (461 MB)")
        self.btn_download_model.setStyleSheet(
            "background-color: #2563EB; color: white; font-weight: bold; padding: 6px 14px; border-radius: 6px; margin-top: 6px;"
        )
        self.btn_download_model.setVisible(False)
        self.btn_download_model.clicked.connect(self._start_model_download)
        layout.addWidget(self.btn_download_model)

        self.progress_model = QProgressBar()
        self.progress_model.setRange(0, 100)
        self.progress_model.setValue(0)
        self.progress_model.setStyleSheet(
            "QProgressBar { background-color: #1E293B; border: 1px solid #334155; border-radius: 4px; height: 14px; text-align: center; color: white; font-size: 10px; }"
            "QProgressBar::chunk { background-color: #10B981; border-radius: 3px; }"
        )
        self.progress_model.setVisible(False)
        layout.addWidget(self.progress_model)

        self.lbl_download_status = QLabel()
        self.lbl_download_status.setStyleSheet("font-size: 11px; color: #94A3B8; margin-top: 2px;")
        self.lbl_download_status.setVisible(False)
        layout.addWidget(self.lbl_download_status)

        self.chk_translate = QCheckBox("Translate what I say into English")
        self.chk_translate.setChecked(self.config.get("translate_to_english", False))
        layout.addWidget(self.chk_translate)

        self.combo_lang.currentIndexChanged.connect(self._on_language_model_guidance)
        self.chk_translate.toggled.connect(self._on_language_model_guidance)
        self._on_language_model_guidance()

        layout.addStretch()
        return card

    def _on_language_model_guidance(self, *_args):
        language = self.combo_lang.currentData()
        translate_enabled = bool(hasattr(self, "chk_translate") and self.chk_translate.isChecked())
        worker = getattr(self, "_download_worker", None)
        is_downloading = bool(worker is not None and worker.isRunning())

        if language == "ta" and not translate_enabled:
            small_path = STTEngine.resolve_model_path("small")
            has_small = bool(small_path and os.path.isfile(os.path.join(small_path, "model.bin")))
            has_tamil_specialist = False
            try:
                from engine.onnx_asr.harness import get_specialist_harness
                has_tamil_specialist = get_specialist_harness().is_available("ta")
            except Exception:
                has_tamil_specialist = False

            self._wizard_download_size = "indicconformer-ta"
            if has_tamil_specialist:
                self.lbl_language_model.setText(
                    "✓ Tamil Specialist ASR (IndicConformer, 131 MB) found locally. FlowPilot will use it for Tamil & Tanglish dictation. "
                    "Hindi, Tamil, and Malayalam are experimental; test a short phrase before relying on the result."
                )
                self.lbl_language_model.setStyleSheet("font-size: 11px; color: #F59E0B; margin-top: 4px;")
                if hasattr(self, "btn_download_model"):
                    self.btn_download_model.setVisible(False)
                if not is_downloading:
                    if hasattr(self, "progress_model"):
                        self.progress_model.setVisible(False)
                    if hasattr(self, "lbl_download_status"):
                        self.lbl_download_status.setVisible(False)
            elif has_small:
                self.lbl_language_model.setText(
                    "✓ Local small model file found, and the Tamil Specialist ASR (IndicConformer, 131 MB) is available below for faster, higher-accuracy Tamil & Tanglish. "
                    "Hindi, Tamil, and Malayalam are experimental; test a short phrase before relying on the result."
                )
                self.lbl_language_model.setStyleSheet("font-size: 11px; color: #F59E0B; margin-top: 4px;")
                if hasattr(self, "btn_download_model"):
                    if not is_downloading:
                        self.btn_download_model.setText("Download Tamil Specialist Model (131 MB)")
                    self.btn_download_model.setVisible(True)
            else:
                self.lbl_language_model.setText(
                    "Tamil Specialist ASR model (131 MB) is not yet installed. Download IndicConformer below for offline Tamil & Tanglish dictation. "
                    "Hindi, Tamil, and Malayalam are experimental; test a short phrase before relying on the result."
                )
                self.lbl_language_model.setStyleSheet("font-size: 11px; color: #F59E0B; margin-top: 4px;")
                if hasattr(self, "btn_download_model"):
                    if not is_downloading:
                        self.btn_download_model.setText("Download Tamil Specialist Model (131 MB)")
                    self.btn_download_model.setVisible(True)
            return

        if language in ("hi", "ta", "ml"):
            self._wizard_download_size = "small"
            if hasattr(self, "btn_download_model") and not is_downloading:
                self.btn_download_model.setText("Download Multilingual Model (461 MB)")
            small_path = STTEngine.resolve_model_path("small")
            has_small = bool(small_path and os.path.isfile(os.path.join(small_path, "model.bin")))
            if has_small:
                self.lbl_language_model.setText(
                    "✓ Local small model file found. FlowPilot will use it for this language. "
                    "Hindi, Tamil, and Malayalam are experimental; test a short phrase before relying on the result."
                )
                self.lbl_language_model.setStyleSheet("font-size: 11px; color: #F59E0B; margin-top: 4px;")
                if hasattr(self, "btn_download_model"):
                    self.btn_download_model.setVisible(False)
                if not is_downloading:
                    if hasattr(self, "progress_model"):
                        self.progress_model.setVisible(False)
                    if hasattr(self, "lbl_download_status"):
                        self.lbl_download_status.setVisible(False)
            else:
                self.lbl_language_model.setText(
                    "Local small model file was not found. Download or install the model before relying on this language. "
                    "Hindi, Tamil, and Malayalam are experimental; test a short phrase before relying on the result."
                )
                self.lbl_language_model.setStyleSheet("font-size: 11px; color: #F59E0B; margin-top: 4px;")
                if hasattr(self, "btn_download_model"):
                    self.btn_download_model.setVisible(True)
        elif language == "pl":
            self._wizard_download_size = "small"
            if hasattr(self, "btn_download_model") and not is_downloading:
                self.btn_download_model.setText("Download Multilingual Model (461 MB)")
            small_path = STTEngine.resolve_model_path("small")
            has_small = bool(small_path and os.path.isfile(os.path.join(small_path, "model.bin")))
            if has_small:
                self.lbl_language_model.setText(
                    "✓ Local small model file found. FlowPilot will use it for accurate Polish dictation."
                )
                self.lbl_language_model.setStyleSheet("font-size: 11px; color: #10B981; margin-top: 4px;")
                if hasattr(self, "btn_download_model"):
                    self.btn_download_model.setVisible(False)
                if not is_downloading:
                    if hasattr(self, "progress_model"):
                        self.progress_model.setVisible(False)
                    if hasattr(self, "lbl_download_status"):
                        self.lbl_download_status.setVisible(False)
            else:
                self.lbl_language_model.setText(
                    "Polish accuracy improves substantially with the multilingual small model (18% WER vs ~50% on bundled base). Download the 461 MB weights below."
                )
                self.lbl_language_model.setStyleSheet("font-size: 11px; color: #F59E0B; margin-top: 4px;")
                if hasattr(self, "btn_download_model"):
                    self.btn_download_model.setVisible(True)
        else:
            self.lbl_language_model.setText("")
            if hasattr(self, "btn_download_model"):
                self.btn_download_model.setVisible(False)
            if not is_downloading:
                if hasattr(self, "progress_model"):
                    self.progress_model.setVisible(False)
                if hasattr(self, "lbl_download_status"):
                    self.lbl_download_status.setVisible(False)

    def _start_model_download(self):
        try:
            from engine.model_downloader import ModelDownloadWorker
        except ImportError:
            ModelDownloadWorker = None

        if not ModelDownloadWorker:
            QMessageBox.warning(self, "Download Unavailable", "Background download worker is unavailable.")
            return

        target_size = getattr(self, "_wizard_download_size", "small")
        self.btn_download_model.setEnabled(False)
        self.btn_download_model.setText(
            "Downloading Tamil Specialist (131 MB)..." if target_size == "indicconformer-ta" else "Downloading model..."
        )
        self.progress_model.setVisible(True)
        self.progress_model.setValue(0)
        self.lbl_download_status.setStyleSheet("font-size: 11px; color: #94A3B8; margin-top: 2px;")
        self.lbl_download_status.setVisible(True)
        self.lbl_download_status.setText(
            "Connecting to FlowPilot GitHub release (models-v1)..."
            if target_size == "indicconformer-ta"
            else "Connecting to Hugging Face model repository..."
        )

        self._download_worker = ModelDownloadWorker(size=target_size)
        self._download_worker.progress.connect(self._on_download_progress)
        self._download_worker.download_finished.connect(self._on_download_finished)
        self._download_worker.start()

    def _on_download_progress(self, pct, done, total, fname):
        self.progress_model.setValue(pct)
        mb_done = done / (1024 * 1024)
        mb_total = total / (1024 * 1024)
        self.lbl_download_status.setText(f"Downloading {fname}: {mb_done:.1f} MB / {mb_total:.1f} MB ({pct}%)")

    def _on_download_finished(self, success, message, dest):
        target_size = getattr(self, "_wizard_download_size", "small")
        if self._setup_finished and target_size == "small":
            self._report_background_model(success, "small", SMALL_MODEL_LANGUAGES)
            return
        self.btn_download_model.setEnabled(True)
        if success:
            self.btn_download_model.setVisible(False)
            self.progress_model.setVisible(False)
            self.lbl_download_status.setVisible(False)
            if target_size == "small":
                self.config["local_model_size"] = "small"
            self._on_language_model_guidance()
        else:
            self.btn_download_model.setText("Retry Download")
            self.lbl_download_status.setText(f"Download error: {message}")
            self.lbl_download_status.setStyleSheet("font-size: 11px; color: #EF4444;")

    # --- Step 4: Dictation Hotkey Setup ---
    def _build_hotkey_step(self) -> QWidget:
        card, layout = surface()

        layout.addWidget(label("4. Choose your shortcut", "section"))
        layout.addWidget(label("It works in every app. A single key such as F9 suits holding to talk; a combination suits press to start, press to stop."))
        layout.addWidget(QLabel("How to dictate"))
        mode_box = QHBoxLayout()
        self.radio_toggle = QRadioButton("Press to start, press again to stop")
        self.radio_ptt = QRadioButton("Hold the key while speaking")
        self.btn_group_mode = QButtonGroup(self)
        self.btn_group_mode.addButton(self.radio_toggle)
        self.btn_group_mode.addButton(self.radio_ptt)

        cur_mode = self.config.get("hotkey_mode", "toggle")
        if cur_mode == "push_to_talk":
            self.radio_ptt.setChecked(True)
        else:
            self.radio_toggle.setChecked(True)
        mode_box.addWidget(self.radio_toggle)
        mode_box.addWidget(self.radio_ptt)
        layout.addLayout(mode_box)

        # Hotkey Selection Row
        layout.addWidget(QLabel("Shortcut"))
        hk_row = QHBoxLayout()
        self.combo_hotkey = QComboBox()
        self.combo_hotkey.setEditable(True)
        self.combo_hotkey.addItems([
            "F9",
            "Ctrl+Shift+Space",
            "F8",
            "Ctrl+Alt+Space",
            "Win+Alt+Space",
            "Ctrl+F9",
            "Ctrl+Alt+D"
        ])
        cur_hk = shortcut_text(self.config.get("hotkey"))
        self.combo_hotkey.setCurrentText(cur_hk)
        hk_row.addWidget(self.combo_hotkey, 3)

        self.btn_test_wizard_hk = QPushButton("Check it is free")
        self.btn_test_wizard_hk.clicked.connect(self._test_wizard_hotkey)
        hk_row.addWidget(self.btn_test_wizard_hk, 1)
        layout.addLayout(hk_row)

        self.lbl_wizard_hk_status = QLabel("")
        layout.addWidget(self.lbl_wizard_hk_status)

        layout.addStretch()
        return card

    @staticmethod
    def _build_recovery_box() -> QWidget:
        box, box_layout = surface("heroSurface")
        box_layout.setSpacing(6)
        box_layout.addWidget(QLabel("If text does not land where you want it"))
        box_layout.addWidget(label("Ctrl+Alt+V or Alt+Shift+Z pastes your last dictation again."))
        box_layout.addWidget(label("Alt+Shift+X copies it to the clipboard."))
        return box

    def _test_wizard_hotkey(self):
        hk = self.combo_hotkey.currentText().strip()
        if not hk:
            self.lbl_wizard_hk_status.setStyleSheet("color: #EF4444; font-size: 12px;")
            self.lbl_wizard_hk_status.setText("Please enter or select a hotkey to test.")
            return
        cur_hk = self.config.get("hotkey", "")
        avail, msg = Win32HotkeyService.test_hotkey_availability(hk, currently_active_hotkey=cur_hk)
        if avail:
            self.lbl_wizard_hk_status.setStyleSheet("color: #10B981; font-weight: bold; font-size: 12px;")
            self.lbl_wizard_hk_status.setText(f"✓ {msg}")
        else:
            self.lbl_wizard_hk_status.setStyleSheet("color: #EF4444; font-weight: bold; font-size: 12px;")
            self.lbl_wizard_hk_status.setText(f"✗ {msg}")

    # --- Step 5: Practice & Recovery ---
    def _build_trial_step(self) -> QWidget:
        card, layout = surface()

        layout.addWidget(label("5. Try it", "section"))
        self.lbl_practice = label("")
        layout.addWidget(self.lbl_practice)
        self.trial_text = QTextEdit()
        self.trial_text.setPlaceholderText("Your words appear here.")
        self.trial_text.setFixedHeight(110)
        layout.addWidget(self.trial_text)

        layout.addWidget(self._build_recovery_box())
        layout.addWidget(label("Apps running as administrator can refuse text from other programs. The shortcuts above recover it."))
        layout.addStretch()
        return card

    def _refresh_practice_text(self):
        """Practice uses the shortcut that is active now; the one chosen here starts after setup."""
        active = shortcut_text(self.config.get("hotkey"))
        hold = self.config.get("hotkey_mode", "toggle") == "push_to_talk"
        how = f"hold {active}, say a sentence and let go" if hold else f"press {active}, say a sentence and press it again"
        chosen = shortcut_text(self.combo_hotkey.currentText())
        later = f" Your new shortcut, {chosen}, starts when you finish setup." if chosen.lower() != active.lower() else ""
        self.lbl_practice.setText(f"Click in the box, {how}.{later}")

    # --- Navigation Logic ---
    def _on_next(self):
        curr = self.stack.currentIndex()
        if curr == 0:
            self._stop_mic_test()
            self.stack.setCurrentIndex(1)
            self.lbl_step_indicator.setText("Step 2 of 5")
            self.btn_back.setEnabled(True)
            self.btn_next.setText("Next: Language →")
        elif curr == 1:
            self.stack.setCurrentIndex(2)
            self.lbl_step_indicator.setText("Step 3 of 5")
            self.btn_back.setEnabled(True)
            self.btn_next.setText("Next: Shortcut →")
        elif curr == 2:
            self.stack.setCurrentIndex(3)
            self.lbl_step_indicator.setText("Step 4 of 5")
            self.btn_back.setEnabled(True)
            self.btn_next.setText("Next: Practice →")
        elif curr == 3:
            self._refresh_practice_text()
            self.stack.setCurrentIndex(4)
            self.trial_text.setFocus()
            self.lbl_step_indicator.setText("Step 5 of 5")
            self.btn_back.setEnabled(True)
            self.btn_next.setText("Finish setup ✓")
        elif curr == 4:
            self._finish_setup()

    def _on_back(self):
        curr = self.stack.currentIndex()
        if curr == 1:
            self.stack.setCurrentIndex(0)
            self.lbl_step_indicator.setText("Step 1 of 5")
            self.btn_back.setEnabled(False)
            self.btn_next.setText("Next: Speech model →")
        elif curr == 2:
            self.stack.setCurrentIndex(1)
            self.lbl_step_indicator.setText("Step 2 of 5")
            self.btn_next.setText("Next: Language →")
        elif curr == 3:
            self.stack.setCurrentIndex(2)
            self.lbl_step_indicator.setText("Step 3 of 5")
            self.btn_next.setText("Next: Shortcut →")
        elif curr == 4:
            self.stack.setCurrentIndex(3)
            self.lbl_step_indicator.setText("Step 4 of 5")
            self.btn_next.setText("Next: Practice →")

    def _finish_setup(self):
        self._stop_mic_test()
        # Persist user choices
        self.config["first_run_completed"] = True
        sel_mic = self.combo_mics.currentData()
        if isinstance(sel_mic, dict):
            self.config["audio_input_selection"] = sel_mic
            from engine.audio_devices import resolve_audio_input
            res = resolve_audio_input(sel_mic)
            self.config["audio_device_index"] = res.device_index
        else:
            self.config["audio_device_index"] = sel_mic
            from engine.audio_devices import build_device_selection
            self.config["audio_input_selection"] = build_device_selection(sel_mic)
        selected_lang = self.combo_lang.currentData()
        self.config["language"] = selected_lang or "auto"
        translate_enabled = self.chk_translate.isChecked()
        small_path = STTEngine.resolve_model_path("small")
        has_small = bool(small_path and os.path.isfile(os.path.join(small_path, "model.bin")))

        if selected_lang == "ta" and not translate_enabled:
            has_specialist = False
            try:
                from engine.onnx_asr.harness import get_specialist_harness
                has_specialist = get_specialist_harness().is_available("ta")
            except Exception:
                has_specialist = False
            if not has_specialist and not has_small:
                QMessageBox.warning(
                    self, "Local model unavailable",
                    "Neither the Tamil Specialist model (131 MB) nor the Whisper small model is installed locally. Download the Tamil model in Step 3 or choose another language before finishing setup.",
                )
                return
            if has_small and self.config.get("local_model_size", "base") == "base":
                self.config["local_model_size"] = "small"
        elif selected_lang in ("hi", "ta", "ml") and self.config.get("local_model_size", "base") == "base":
            if not has_small:
                QMessageBox.warning(
                    self, "Local model unavailable",
                    "The recommended small model is not installed locally. Install its weights or choose another language before finishing setup.",
                )
                return
            self.config["local_model_size"] = "small"
        elif selected_lang == "pl" and has_small and self.config.get("local_model_size", "base") == "base":
            self.config["local_model_size"] = "small"

        if (selected_lang == "en" and self.config.get("local_model_size", "base") == "base"
                and STTEngine.is_model_available(PARAKEET_MODEL_ID)):
            self.config["local_model_size"] = PARAKEET_MODEL_ID

        self.config["translate_to_english"] = translate_enabled

        # Save chosen hotkey and trigger mode
        hk = self.combo_hotkey.currentText().strip()
        if hk:
            self.config["hotkey"] = hk
        self.config["hotkey_mode"] = "push_to_talk" if self.radio_ptt.isChecked() else "toggle"

        save_config(self.config)

        self._setup_finished = True  # a running download goes on and reports back when it ends
        self.setup_completed.emit(self.config)
        self.accept()

    def closeEvent(self, event):
        self._stop_mic_test()
        for worker in (getattr(self, "_download_worker", None), self._english_worker):
            if worker is not None and worker.isRunning():
                worker.cancel()
        super().closeEvent(event)
