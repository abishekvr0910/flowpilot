"""Corner Cat: the perching theme character (overlay phase 2).

Pins the behavior rules from the shareable overlay handoff: the cat wakes only
on speech-level audio and hops exactly once per genuinely completed utterance;
silence, opening the microphone, cancelled or failed sessions (including
blocked password fields), repeated finals, and stale sessions never hop. Also
pins that the perch is focus-safe, paints, follows its companion's visibility,
and that the desktop app feeds it only engine payloads.
"""

import os
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("FLOWPILOT_HEADLESS", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from engine.theme_loader import BUILTIN_CHARACTERS, discover
from ui.perch_behavior import AWAKE_HOLD_MS, HOP_MS, SPEECH_LEVEL, PerchBehavior

REPO = Path(__file__).resolve().parent.parent
NO_INSTALLED = Path("definitely/does/not/exist")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def catalog():
    return discover(bundled=REPO / "themes", installed=NO_INSTALLED)


@pytest.fixture
def cat_theme(catalog):
    theme = catalog.get("corner-cat")
    assert theme is not None, [i.describe() for i in catalog.issues]
    return theme


def _spoken_session(behavior: PerchBehavior, sid: str = "s1", t: float = 0.0) -> None:
    behavior.begin_session(sid)
    behavior.on_level(0.4, t)


# --------------------------------------------------------------------------- #
# pack + loader
# --------------------------------------------------------------------------- #

def test_corner_cat_pack_loads_with_its_character(catalog, cat_theme):
    assert "corner-cat" in BUILTIN_CHARACTERS
    assert cat_theme.character == "corner-cat"
    assert cat_theme.is_bundled
    assert not catalog.issues


# --------------------------------------------------------------------------- #
# behavior rules (pure, no Qt)
# --------------------------------------------------------------------------- #

def test_starts_asleep_and_opening_the_mic_does_not_wake():
    behavior = PerchBehavior()
    assert behavior.is_sleeping(0.0)
    behavior.begin_session("s1")
    assert behavior.is_sleeping(10.0)


def test_room_noise_below_speech_level_does_not_wake():
    behavior = PerchBehavior()
    behavior.begin_session("s1")
    behavior.on_level(SPEECH_LEVEL * 0.5, 100.0)
    assert behavior.is_sleeping(100.0)


def test_speech_wakes_then_it_falls_back_asleep():
    behavior = PerchBehavior()
    behavior.on_level(SPEECH_LEVEL, 100.0)
    assert behavior.is_awake(100.0)
    assert behavior.is_awake(100.0 + AWAKE_HOLD_MS - 1)
    assert behavior.is_sleeping(100.0 + AWAKE_HOLD_MS + 1)


def test_one_genuine_completion_hops_exactly_once():
    behavior = PerchBehavior()
    _spoken_session(behavior, "s1", 0.0)
    assert behavior.on_final("s1", 500.0) is True
    assert behavior.is_hopping(500.0), "the hop starts at the instant it is granted"
    assert behavior.is_hopping(500.0 + HOP_MS / 2)
    assert not behavior.is_hopping(500.0 + HOP_MS)
    assert 0.0 < behavior.hop_phase(500.0 + HOP_MS / 2) < 1.0
    assert behavior.hop_phase(500.0 + HOP_MS + 1) == 0.0
    # A repeated final for the same session (e.g. re-sent payload) never re-hops.
    assert behavior.on_final("s1", 2000.0) is False


def test_silent_session_never_hops():
    behavior = PerchBehavior()
    behavior.begin_session("s1")
    behavior.on_level(0.0, 10.0)
    assert behavior.on_final("s1", 500.0) is False
    assert behavior.hop_phase(600.0) == 0.0


def test_cancelled_or_failed_session_never_hops_even_if_a_final_arrives_late():
    behavior = PerchBehavior()
    _spoken_session(behavior, "s1")
    behavior.end_session("s1")
    assert behavior.on_final("s1", 500.0) is False


def test_stale_session_final_never_hops():
    behavior = PerchBehavior()
    _spoken_session(behavior, "old")
    behavior.begin_session("new")
    assert behavior.on_final("old", 500.0) is False


def test_final_without_session_id_or_without_any_session_never_hops():
    behavior = PerchBehavior()
    assert behavior.on_final("s1", 10.0) is False
    _spoken_session(behavior, "s1")
    assert behavior.on_final("", 20.0) is False


def test_each_new_spoken_session_gets_its_own_single_hop():
    behavior = PerchBehavior()
    _spoken_session(behavior, "a", 0.0)
    assert behavior.on_final("a", 100.0) is True
    _spoken_session(behavior, "b", 3000.0)
    assert behavior.on_final("b", 3100.0) is True
    assert behavior.on_final("b", 3200.0) is False


def test_ending_some_other_session_keeps_the_current_one():
    behavior = PerchBehavior()
    _spoken_session(behavior, "current")
    behavior.end_session("someone-else")
    assert behavior.on_final("current", 50.0) is True


def test_bad_levels_are_ignored():
    behavior = PerchBehavior()
    behavior.on_level("loud", 0.0)
    behavior.on_level(None, 0.0)
    assert behavior.is_sleeping(0.0)
    behavior.on_level(7.0, 0.0)  # clamped, still counts as speech
    assert behavior.level == 1.0


# --------------------------------------------------------------------------- #
# overlay perch (offscreen Qt)
# --------------------------------------------------------------------------- #

def _painted_pixels(widget) -> int:
    image = widget.grab().toImage()
    count = 0
    for y in range(0, image.height(), 2):
        for x in range(0, image.width(), 2):
            if image.pixelColor(x, y).alpha() > 0:
                count += 1
    return count


def test_cat_theme_perches_immediately_and_is_focus_safe(cat_theme, app):
    from ui.theme_overlay import ThemeOverlay

    overlay = ThemeOverlay()
    overlay.apply_theme(cat_theme)
    app.processEvents()
    assert overlay.is_perching
    flags = overlay.windowFlags()
    assert flags & Qt.WindowDoesNotAcceptFocus
    assert flags & Qt.WindowTransparentForInput
    assert overlay.testAttribute(Qt.WA_ShowWithoutActivating)
    assert overlay.focusPolicy() == Qt.NoFocus
    assert _painted_pixels(overlay) > 20, "sleeping cat should paint"
    overlay.close()


def test_warden_and_words_only_themes_do_not_perch(catalog, app):
    from ui.theme_overlay import ThemeOverlay

    overlay = ThemeOverlay()
    overlay.apply_theme(catalog.get("verdant-arcana"))
    app.processEvents()
    assert not overlay.isVisible()
    overlay.set_level(0.9)  # ignored without a perch
    assert not overlay.isVisible()
    overlay.close()


def test_words_then_back_to_the_perch(cat_theme, app):
    from ui.theme_overlay import ThemeOverlay

    overlay = ThemeOverlay()
    overlay.apply_theme(cat_theme)
    overlay.begin_session("s1")
    overlay.set_level(0.5)
    assert overlay.show_utterance("the cat heard me", session_id="s1") is True
    app.processEvents()
    assert overlay.is_revealing
    assert overlay.behavior.is_hopping(overlay.now_ms())
    caption_width = overlay.width()
    assert _painted_pixels(overlay) > 50

    overlay._finish_caption()  # what the fade ends with
    app.processEvents()
    assert overlay.is_perching
    assert overlay.width() < 220 and overlay.width() != caption_width
    overlay.close()


def test_unspoken_final_shows_words_but_does_not_hop(cat_theme, app):
    from ui.theme_overlay import ThemeOverlay

    overlay = ThemeOverlay()
    overlay.apply_theme(cat_theme)
    overlay.begin_session("s1")
    assert overlay.show_utterance("thank you", session_id="s1") is True
    assert not overlay.behavior.is_hopping(overlay.now_ms())
    overlay.close()


def test_perch_hides_with_its_companion_and_returns(cat_theme, app):
    from ui.theme_overlay import ThemeOverlay

    companion = QWidget()
    companion.setFixedSize(80, 80)
    companion.show()
    overlay = ThemeOverlay()
    overlay.set_anchor(companion)
    overlay.apply_theme(cat_theme)
    app.processEvents()
    assert overlay.isVisible()

    companion.hide()
    overlay._on_tick()
    assert not overlay.isVisible()

    companion.show()
    overlay._on_tick()
    assert overlay.isVisible()
    overlay.close()
    companion.close()


def test_theme_off_and_reduced_motion(cat_theme, app):
    from ui.theme_overlay import ThemeOverlay

    overlay = ThemeOverlay()
    overlay.set_reduced_motion(True)
    overlay.apply_theme(cat_theme)
    overlay.begin_session("s1")
    overlay.set_level(0.5)
    overlay.show_utterance("calm words", session_id="s1")
    app.processEvents()
    assert _painted_pixels(overlay) > 50  # still paints, just without motion
    overlay.apply_theme(None)
    assert not overlay.isVisible()
    overlay.close()


# --------------------------------------------------------------------------- #
# desktop wiring: engine payloads only
# --------------------------------------------------------------------------- #

class _RecordingOverlay:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))
            return True
        return record


def _feed(payloads, active=True):
    from desktop_app import FlowPilotApp

    overlay = _RecordingOverlay()
    stub = SimpleNamespace(theme_overlay=overlay, _active_theme=object() if active else None, hud="HUD")
    for payload in payloads:
        FlowPilotApp._feed_theme_overlay(stub, payload)
    return [(name, args, kwargs) for name, args, kwargs in overlay.calls]


def test_desktop_feeds_session_level_and_final():
    calls = _feed([
        {"state": "starting", "session_id": "s1"},
        {"state": "audio_level", "level": 0.3},
        {"state": "pasted", "session_id": "s1", "text": "hello there", "injection_confirmed": True},
    ])
    names = [name for name, _, _ in calls]
    assert names == ["begin_session", "clear_words", "set_level", "show_utterance"]
    _, args, kwargs = calls[-1]
    assert args == ("hello there",)
    assert kwargs == {"anchor": "HUD", "session_id": "s1"}


def test_desktop_cancel_and_password_block_end_the_session_without_words():
    calls = _feed([
        {"state": "starting", "session_id": "s1"},
        {"state": "error", "session_id": "s1", "message": "Target is a password or credential field"},
    ])
    assert [name for name, _, _ in calls] == ["begin_session", "clear_words", "end_session", "clear_words"]
    assert calls[2][1] == ("s1",)


def test_desktop_recovery_replay_never_reaches_the_overlay():
    calls = _feed([{"state": "pasted", "session_id": "s1", "text": "old", "recovery_action": True}])
    assert calls == []


def test_desktop_with_theme_off_never_shows_words():
    calls = _feed([{"state": "pasted", "session_id": "s1", "text": "hello"}], active=False)
    assert calls == []


if __name__ == "__main__":
    sys.exit(int(pytest.main([__file__, "-q"])))
