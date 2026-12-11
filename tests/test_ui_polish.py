"""What a new user sees: readable screens, a working microphone test, true model text.

Renders the real setup wizard, main window and Settings in both themes with a fresh
profile and checks that text is not cut off, hidden or swallowed. Also pins the
microphone test's sample-rate fallback, the microphone list, and the English model offer.
"""

import copy
import os
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("FLOWPILOT_HEADLESS", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QLabel, QStackedWidget,
                               QTabBar, QTableWidget)

from ui.workspace_style import _readable_text, contrast, shortcut_text

THEMES = ("sand", "obsidian")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def profile(qapp):
    with tempfile.TemporaryDirectory(prefix="fp_polish_") as tmp:
        env = {"HOME": tmp, "USERPROFILE": tmp, "FLOWPILOT_CONFIG_DIR": tmp,
               "FLOWPILOT_CONFIG_FILE": str(Path(tmp) / "config.json")}
        with patch.dict(os.environ, env):
            from engine.config import DEFAULT_CONFIG
            yield SimpleNamespace(path=Path(tmp), config=copy.deepcopy(DEFAULT_CONFIG))


def _pages(stack):
    for index in range(stack.count()):
        stack.setCurrentIndex(index)
        QApplication.processEvents()
        yield index


def cut_off_labels(root):
    """Visible one-line texts whose drawing area is lower than the text itself."""
    cut = []
    for item in root.findChildren(QLabel):
        if item.isVisible() and item.text().strip() and item.contentsRect().height() < item.fontMetrics().height() - 2:
            cut.append(item.text()[:50])
    return cut


def swallowed_ampersands(root):
    """Qt turns "A & B" on buttons and tabs into "A  B" unless it is written "&&"."""
    texts = [b.text() for b in root.findChildren(QAbstractButton)]
    for bar in root.findChildren(QTabBar):
        texts += [bar.tabText(i) for i in range(bar.count())]
    return [t for t in texts if re.search(r"(?<!&)&(?!&)\s", t)]


def _wizard(config, installed=False, gpu=True):
    from engine.parakeet_engine import PARAKEET_MODEL_ID
    from engine.stt_engine import STTEngine
    from ui.setup_wizard import SetupWizardDialog
    real = STTEngine.is_model_available.__func__
    with patch.object(STTEngine, "is_model_available",
                      classmethod(lambda cls, size: installed if size == PARAKEET_MODEL_ID else real(cls, size))), \
         patch("engine.parakeet_engine.gpu_available", return_value=gpu):
        return SetupWizardDialog(config=config)


@pytest.mark.parametrize("theme", THEMES)
def test_setup_wizard_shows_all_its_text(profile, theme):
    wizard = _wizard(dict(profile.config, ui_theme=theme))
    wizard.show()
    for index in _pages(wizard.stack):
        assert cut_off_labels(wizard) == [], f"step {index + 1}"
    assert swallowed_ampersands(wizard) == []
    wizard.close()


@pytest.mark.parametrize("theme", THEMES)
def test_main_window_shows_all_its_text(profile, theme):
    from engine.personalization import PersonalizationEngine
    from ui.flowpilot_dashboard import FlowPilotDashboard
    window = FlowPilotDashboard(config=dict(profile.config, ui_theme=theme), on_save_config=lambda c: True,
                                on_dictate=lambda: None,
                                personalization=PersonalizationEngine(storage_path=profile.path / "p.json"))
    window.show()
    stack = max(window.findChildren(QStackedWidget), key=lambda s: s.count())
    for index in _pages(stack):
        assert cut_off_labels(window) == [], f"page {index + 1}"
    assert swallowed_ampersands(window) == []
    for table in window.findChildren(QTableWidget):
        for row in range(table.rowCount()):
            for column in range(table.columnCount()):
                cell = table.item(row, column)
                assert cell is None or cell.foreground().style().value == 0, "cells take the theme's text color"
    window.close()


def test_white_text_stays_white_only_on_colored_buttons():
    assert "color: #ffffff" in _readable_text("QPushButton { background-color: #dc2626; color: #FFFFFF; }")
    assert "color: #252923" in _readable_text("QPushButton { background-color: #ffffff; color: #ffffff; }")
    assert "color: #252923" in _readable_text("color: #ffffff; font-weight: bold;")
    assert "color: #ffffff" in _readable_text("background-color: #991B1B;")  # an inline red button
    assert contrast("#ffffff", "#000000") == pytest.approx(21)


def test_shortcuts_read_the_way_people_write_them():
    assert shortcut_text("<ctrl>+<shift>+<space>") == "Ctrl+Shift+Space"
    assert shortcut_text("F9") == "F9" and shortcut_text(None) == "Ctrl+Shift+Space"


# -- microphone ---------------------------------------------------------------

class FakeSoundDevice:
    """A built-in microphone that accepts only its own 48 kHz stereo format."""

    def __init__(self, rate=48000, channels=(2,)):
        self.rate, self.channels, self.tried = rate, channels, []

    def query_devices(self, device, kind):
        return {"default_samplerate": float(self.rate), "max_input_channels": 4}

    def InputStream(self, samplerate, channels, device, callback):
        self.tried.append((samplerate, channels))
        if samplerate != self.rate or channels not in self.channels:
            raise RuntimeError("Invalid sample rate [PaErrorCode -9997]")
        return SimpleNamespace(samplerate=samplerate, channels=channels)


def test_microphone_test_opens_a_48khz_microphone(qapp):
    from ui import setup_wizard
    fake = FakeSoundDevice()
    with patch.object(setup_wizard, "sd", fake):
        stream = setup_wizard.SetupWizardDialog._open_test_stream(25, None)
    assert (stream.samplerate, stream.channels) == (48000, 2)
    assert fake.tried == [(16000, 1), (48000, 1), (48000, 2)]


def test_microphone_test_reports_the_first_error_when_nothing_opens(qapp):
    from ui import setup_wizard
    with patch.object(setup_wizard, "sd", FakeSoundDevice(channels=())), pytest.raises(RuntimeError, match="9997"):
        setup_wizard.SetupWizardDialog._open_test_stream(25, None)


DEVICES = [
    {"index": 1, "name": "Headset", "host_api": "Windows WASAPI", "max_input_channels": 1},
    {"index": 2, "name": "Input (@System32\\drivers\\bthhfenum.sys,#2;%1\n)", "host_api": "Windows WDM-KS",
     "max_input_channels": 1},
]


def _picker(config, devices):
    from ui.audio_input_picker import populate_audio_inputs
    combo = QComboBox()
    with patch("ui.audio_input_picker.get_audio_input_devices", return_value=devices):
        populate_audio_inputs(combo, config)
    return combo


def test_microphone_list_hides_raw_driver_duplicates(qapp):
    combo = _picker({"audio_input_selection": {"mode": "default"}}, DEVICES)
    assert [combo.itemText(i) for i in range(combo.count())] == [
        "Windows System Default Recording Device", "Headset [Windows WASAPI]"]


def test_microphone_list_keeps_a_raw_device_that_is_in_use_or_the_only_one(qapp):
    from engine.audio_devices import build_device_selection
    combo = _picker({"audio_input_selection": build_device_selection(2, DEVICES)}, DEVICES)
    assert combo.count() == 3 and "WDM-KS" in combo.currentText() and "\n" not in combo.currentText()
    assert _picker({"audio_input_selection": {"mode": "default"}}, DEVICES[1:]).count() == 2


# -- the English model offer --------------------------------------------------

def test_english_model_is_offered_only_where_it_is_fast(profile):
    assert not _wizard(profile.config, gpu=True).english_box.isHidden()
    assert _wizard(profile.config, gpu=False).english_box.isHidden()
    ready = _wizard(profile.config, installed=True, gpu=False)
    assert not ready.english_box.isHidden() and ready.btn_download_english.isHidden()


def _finish(wizard, language, installed):
    from engine.stt_engine import STTEngine
    wizard.combo_lang.setCurrentIndex(wizard.combo_lang.findData(language))
    with patch.object(STTEngine, "is_model_available", classmethod(lambda cls, size: installed)), \
         patch("ui.setup_wizard.QMessageBox.warning"):
        wizard._finish_setup()


@pytest.mark.parametrize("language,installed,expected", [
    ("en", True, "parakeet-en"), ("en", False, "base"), ("de", True, "base")])
def test_finishing_setup_uses_the_english_model_only_for_english(profile, language, installed, expected):
    wizard = _wizard(profile.config, installed=installed)
    _finish(wizard, language, installed)
    assert wizard.config["local_model_size"] == expected


def test_finishing_setup_keeps_a_model_the_user_chose(profile):
    wizard = _wizard(dict(profile.config, local_model_size="large-v3-turbo"), installed=True)
    _finish(wizard, "en", True)
    assert wizard.config["local_model_size"] == "large-v3-turbo"


def test_a_download_that_outlives_the_wizard_switches_the_model(profile):
    from engine.config import load_config, save_config
    wizard = _wizard(profile.config)
    results = []
    wizard.background_model_result.connect(lambda config, message: results.append((config, message)))
    _finish(wizard, "en", False)
    wizard._on_english_finished(True, "", "")
    assert results[0][0]["local_model_size"] == "parakeet-en" and "in use" in results[0][1]

    changed = load_config()
    changed["local_model_size"] = "small"
    save_config(changed)
    wizard._on_english_finished(True, "", "")
    assert results[1][0] == {}  # the user chose another model meanwhile
    wizard._on_english_finished(False, "connection lost", "")
    assert results[2][0] == {} and "did not finish" in results[2][1]


def test_stopping_the_download_offers_to_resume(profile):
    wizard = _wizard(profile.config)
    wizard._on_english_finished(False, "Download cancelled by user", "")
    assert wizard.btn_download_english.text() == "Resume download" and not wizard.btn_download_english.isHidden()


if __name__ == "__main__":
    sys.exit(int(pytest.main([__file__, "-q"])))
