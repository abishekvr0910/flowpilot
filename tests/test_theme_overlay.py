"""Word-reveal timeline, layout, and the passive overlay window.

The overlay must never take keyboard focus and must never be able to delay
dictation. These tests pin the timeline bounds, the focus-safety flags, and
that painting actually happens (via a grabbed pixmap) with and without a
character.
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("FLOWPILOT_HEADLESS", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from engine.theme_loader import WordStyle, discover
from ui.theme_overlay import CHARACTER_BOX, ThemeOverlay
from ui.theme_renderer import MAX_TOTAL_REVEAL_MS, MIN_TOTAL_REVEAL_MS, RevealText


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def verdant():
    catalog = discover(bundled=Path(__file__).resolve().parent.parent / "themes",
                       installed=Path("definitely/does/not/exist"))
    theme = catalog.get("verdant-arcana")
    assert theme is not None, [i.describe() for i in catalog.issues]
    return theme


@pytest.fixture
def plain_theme(tmp_path):
    from engine.theme_loader import parse_manifest
    return parse_manifest(
        {
            "schema_version": 1,
            "id": "words-only",
            "name": "Words Only",
            "words": {"effect": "plain", "color": "#FFFFFF", "accent": "#00FF88"},
        },
        tmp_path / "theme.json",
        "installed",
    )


# --------------------------------------------------------------------------- #
# timeline
# --------------------------------------------------------------------------- #

def test_reveal_is_bounded_and_complete_by_the_end(verdant):
    short = RevealText("one two", verdant)
    long_sentence = RevealText(" ".join(f"word{i}" for i in range(40)), verdant)

    for reveal in (short, long_sentence):
        assert MIN_TOTAL_REVEAL_MS <= reveal.total_ms <= MAX_TOTAL_REVEAL_MS
        assert reveal.visible_count(0) == 0
        assert reveal.visible_count(reveal.total_ms) == len(reveal.words)
        assert reveal.is_complete(reveal.total_ms)
        assert not reveal.is_complete(0)


def test_reveal_is_monotonic(verdant):
    reveal = RevealText("alpha bravo charlie delta", verdant)
    counts = [reveal.visible_count(ms) for ms in range(0, reveal.total_ms + 40, 10)]
    assert counts == sorted(counts)
    assert counts[-1] == 4


def test_typical_sentence_lands_near_the_700ms_target(verdant):
    reveal = RevealText("the quick brown fox jumps over the lazy dog again today", verdant)
    # 12 words at 55 ms/word = 660 ms, inside the owner's ~700 ms target.
    assert 600 <= reveal.total_ms <= 760


def test_reduced_motion_shows_everything_at_once(verdant):
    reveal = RevealText("alpha bravo charlie", verdant)
    assert reveal.visible_count(0, reduced_motion=True) == 3
    assert reveal.is_complete(0, reduced_motion=True) is True


def test_empty_text_never_raises(verdant):
    reveal = RevealText("   ", verdant)
    assert reveal.words == []
    assert reveal.visible_count(0) == 0
    assert reveal.is_complete(0) is True


def test_measurement_wraps_and_grows(verdant, app):
    from PySide6.QtGui import QFont

    font = QFont("Segoe UI", 15)
    smallest = RevealText("hi", verdant, max_width=140)
    longest = RevealText(" ".join(["word"] * 60), verdant, max_width=460)

    width_small, height_small = smallest.measure(font)
    width_long, height_long = longest.measure(font)

    assert width_small <= 140 + 20
    assert width_long <= 460 + 20
    assert height_long > height_small
    assert longest.line_count(font) > 1


# --------------------------------------------------------------------------- #
# overlay window
# --------------------------------------------------------------------------- #

def test_overlay_is_focus_safe(verdant, app):
    overlay = ThemeOverlay()
    assert overlay.focusPolicy() == Qt.NoFocus
    assert overlay.testAttribute(Qt.WA_ShowWithoutActivating) is True
    flags = overlay.windowFlags()
    assert flags & Qt.WindowDoesNotAcceptFocus
    assert flags & Qt.WindowStaysOnTopHint
    overlay.close()


def test_overlay_shows_nothing_without_a_theme(app):
    overlay = ThemeOverlay()
    assert overlay.show_utterance("hello world") is False
    assert overlay.isVisible() is False
    overlay.close()


def test_overlay_reveals_and_paints(verdant, app):
    overlay = ThemeOverlay()
    overlay.apply_theme(verdant)
    assert overlay.theme_id == "verdant-arcana"

    assert overlay.show_utterance("spoken words become text", anchor=None) is True
    app.processEvents()
    assert overlay.is_revealing is True
    assert overlay.width() >= 220
    assert overlay.height() >= 64

    pixmap = overlay.grab()
    assert not pixmap.isNull()
    assert pixmap.width() == overlay.width()
    assert pixmap.height() == overlay.height()

    overlay.dismiss()
    assert overlay.isVisible() is False
    overlay.close()


def test_character_pack_widens_the_panel(verdant, plain_theme, app):
    with_character = ThemeOverlay()
    with_character.apply_theme(verdant)
    with_character.show_utterance("a short line", anchor=None)
    app.processEvents()

    words_only = ThemeOverlay()
    words_only.apply_theme(plain_theme)
    words_only.show_utterance("a short line", anchor=None)
    app.processEvents()

    assert with_character.width() >= words_only.width() + CHARACTER_BOX
    assert with_character.height() >= 64
    assert not with_character.grab().isNull()
    assert not words_only.grab().isNull()

    with_character.close()
    words_only.close()


def test_long_utterance_grows_the_panel(verdant, app):
    overlay = ThemeOverlay()
    overlay.apply_theme(verdant)
    overlay.show_utterance("short", anchor=None)
    app.processEvents()
    single = overlay.height()

    overlay.show_utterance(" ".join(["word"] * 60), anchor=None)
    app.processEvents()
    assert overlay.height() > single
    overlay.close()


def test_dismiss_is_safe_when_never_shown(app):
    overlay = ThemeOverlay()
    overlay.dismiss()
    overlay.dismiss()
    assert overlay.isVisible() is False
    overlay.close()


def test_unknown_effect_falls_back_to_plain(verdant, app):
    from engine.theme_loader import ThemeManifest

    forged = ThemeManifest(
        schema_version=1,
        id="forged",
        name="Forged",
        words=WordStyle(effect="sparkle", color="#FFFFFF", accent="#00FF00"),
        reveal_word_ms=40,
        hold_ms=0,
        character="",
        source="installed",
        path=Path("forged"),
    )
    overlay = ThemeOverlay()
    overlay.apply_theme(forged)
    assert overlay.show_utterance("still paints", anchor=None) is True
    app.processEvents()
    assert not overlay.grab().isNull()
    overlay.close()


if __name__ == "__main__":
    sys.exit(int(pytest.main([__file__, "-q"])))
