"""Theme pack validation, discovery precedence, and the speech-event contract.

Pure engine-level checks: no Qt, no microphone, no desktop. These are the rules
that make "install a stranger's theme pack" safe, so they are tested directly
rather than through the UI.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from engine import theme_loader
from engine.speech_events import (
    KIND_PARTIAL_TEXT,
    KIND_SESSION_ENDED,
    KIND_UTTERANCE_FINAL,
    SpeechEvent,
    events_from_state,
    final_event_from_state,
    is_session_ended,
)


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #

def _write_pack(root: Path, folder: str, payload) -> Path:
    pack = root / folder
    pack.mkdir(parents=True, exist_ok=True)
    text = payload if isinstance(payload, str) else json.dumps(payload)
    (pack / "theme.json").write_text(text, encoding="utf-8")
    return pack


def _manifest(**overrides):
    base = {
        "schema_version": 1,
        "id": "mint-ink",
        "name": "Mint Ink",
        "words": {"effect": "glow", "color": "#B9FFD9", "accent": "#36CE84"},
        "reveal": {"word_ms": 55, "hold_ms": 2200},
    }
    base.update(overrides)
    return base


@pytest.fixture
def roots(tmp_path):
    bundled = tmp_path / "bundled"
    installed = tmp_path / "installed"
    bundled.mkdir()
    installed.mkdir()
    return bundled, installed


# --------------------------------------------------------------------------- #
# validation
# --------------------------------------------------------------------------- #

def test_shipped_verdant_pack_is_valid():
    catalog = theme_loader.discover(
        bundled=theme_loader.bundled_themes_dir(),
        installed=Path("definitely/does/not/exist"),
    )
    theme = catalog.get("verdant-arcana")
    assert theme is not None, f"issues={[i.describe() for i in catalog.issues]}"
    assert theme.name == "Verdant Arcana"
    assert theme.words.effect == "arcane_pulse"
    assert theme.character == "verdigris"
    assert theme.is_bundled


def test_template_folder_is_documentation_not_a_theme(roots):
    bundled, installed = roots
    _write_pack(bundled, "_template", _manifest(id="ignored-id", name="Ignored"))
    _write_pack(bundled, ".hidden", _manifest(id="hidden-id", name="Hidden"))
    _write_pack(bundled, "real", _manifest())
    catalog = theme_loader.discover(bundled, installed)
    assert catalog.ids == ("mint-ink",)


def test_bad_inputs_are_issues_not_crashes(roots):
    bundled, installed = roots
    _write_pack(bundled, "broken-json", '{"schema_version": 1,')
    _write_pack(bundled, "no-manifest", "")  # then remove the file
    (bundled / "no-manifest" / "theme.json").unlink()
    _write_pack(bundled, "bad-color", _manifest(id="bad-color", words={"color": "green"}))
    _write_pack(bundled, "bad-effect", _manifest(id="bad-effect", words={"effect": "sparkle"}))
    _write_pack(bundled, "bad-id", _manifest(id="Not Valid"))
    _write_pack(bundled, "bad-schema", _manifest(id="bad-schema", schema_version=99))
    _write_pack(bundled, "oversize", " " * (theme_loader.MAX_MANIFEST_BYTES + 10))

    catalog = theme_loader.discover(bundled, installed)
    assert catalog.ids == ()
    messages = " | ".join(issue.describe() for issue in catalog.issues)
    assert "invalid JSON" in messages
    assert "missing theme.json" in messages
    assert "#RRGGBB" in messages
    assert "unknown words.effect" in messages
    assert "id must be" in messages
    assert "schema_version" in messages
    assert "bytes (limit" in messages


def test_colours_are_uppercased_and_numbers_clamped(roots):
    bundled, installed = roots
    _write_pack(bundled, "clamp", _manifest(
        id="clamp-me",
        words={"effect": "plain", "color": "#aabbcc", "accent": "#ddeeff", "glow_alpha": 9999},
        reveal={"word_ms": 9999, "hold_ms": -5},
    ))
    theme = theme_loader.discover(bundled, installed).get("clamp-me")
    assert theme is not None
    assert theme.words.color == "#AABBCC"
    assert theme.words.accent == "#DDEEFF"
    assert theme.words.glow_alpha == 255
    assert theme.reveal_word_ms == 400
    assert theme.hold_ms == 0


def test_unknown_character_degrades_to_text_only(roots):
    bundled, installed = roots
    _write_pack(bundled, "future", _manifest(id="future-pack", character={"renderer": "not-built-yet"}))
    theme = theme_loader.discover(bundled, installed).get("future-pack")
    assert theme is not None, "an unknown renderer must not reject the whole pack"
    assert theme.character == ""


def test_name_control_characters_are_stripped(roots):
    bundled, installed = roots
    _write_pack(bundled, "ctrl", _manifest(id="ctrl-name", name="Bad\x07Name\x1b"))
    theme = theme_loader.discover(bundled, installed).get("ctrl-name")
    assert theme is not None
    assert theme.name == "BadName"


# --------------------------------------------------------------------------- #
# precedence
# --------------------------------------------------------------------------- #

def test_installed_overrides_bundled_for_same_id(roots):
    bundled, installed = roots
    _write_pack(bundled, "starter", _manifest(id="shared-id", name="Bundled"))
    _write_pack(installed, "mine", _manifest(id="shared-id", name="Mine"))
    catalog = theme_loader.discover(bundled, installed)
    theme = catalog.get("shared-id")
    assert theme is not None
    assert theme.name == "Mine"
    assert theme.source == "installed"
    assert catalog.issues == ()


def test_duplicate_id_within_one_root_keeps_first_and_reports(roots):
    bundled, installed = roots
    _write_pack(bundled, "aaa", _manifest(id="twin", name="Aaa"))
    _write_pack(bundled, "zzz", _manifest(id="twin", name="Zzz"))
    catalog = theme_loader.discover(bundled, installed)
    assert catalog.get("twin").name == "Aaa"
    assert len(catalog.issues) == 1
    assert "duplicate id" in catalog.issues[0].describe()


def test_catalog_orders_bundled_before_installed(roots):
    bundled, installed = roots
    _write_pack(installed, "zebra", _manifest(id="zebra", name="Zebra"))
    _write_pack(bundled, "apple", _manifest(id="apple", name="Apple"))
    catalog = theme_loader.discover(bundled, installed)
    assert catalog.ids == ("apple", "zebra")


def test_frozen_build_finds_themes_under_meipass(tmp_path, monkeypatch):
    """A PyInstaller build must look in ``sys._MEIPASS/themes``, not the repo."""
    frozen = tmp_path / "meipass"
    bundle = frozen / "themes" / "verdant-arcana"
    bundle.mkdir(parents=True)
    bundle.joinpath("theme.json").write_text(
        json.dumps(_manifest(id="verdant-arcana", name="Verdant Arcana",
                             character={"renderer": "verdigris"})),
        encoding="utf-8",
    )
    monkeypatch.setattr(theme_loader.sys, "_MEIPASS", str(frozen), raising=False)
    assert theme_loader.bundled_themes_dir() == frozen / "themes"
    catalog = theme_loader.discover(installed=tmp_path / "absent")
    assert catalog.get("verdant-arcana") is not None


# --------------------------------------------------------------------------- #
# selection keeps the working theme
# --------------------------------------------------------------------------- #

def test_select_off_and_missing(roots):
    bundled, installed = roots
    _write_pack(bundled, "good", _manifest(id="good-pack", name="Good"))
    catalog = theme_loader.discover(bundled, installed)
    previous = catalog.get("good-pack")

    manifest, message = theme_loader.select(catalog, "none", previous)
    assert manifest is None and "disabled" in message.lower()

    manifest, message = theme_loader.select(catalog, "does-not-exist", previous)
    assert manifest is previous, "a missing theme must keep the previous one rendering"
    assert "staying on Good" in message

    manifest, message = theme_loader.select(catalog, "does-not-exist", None)
    assert manifest is None and "stays off" in message

    manifest, message = theme_loader.select(catalog, "good-pack", None)
    assert manifest is not None and message == "Theme: Good"


def test_preview_text_bounds_without_splitting_words():
    long_text = "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima"
    out = theme_loader.preview_text(long_text, limit=30)
    assert out.endswith("…")
    assert len(out) <= 31
    assert not out[:-1].endswith(" ")
    assert theme_loader.preview_text("  spaced\n\ntext  ") == "spaced text"


# --------------------------------------------------------------------------- #
# speech events
# --------------------------------------------------------------------------- #

def test_final_event_requires_delivered_text():
    assert final_event_from_state({"state": "listening", "text": "hi"}) is None
    assert final_event_from_state({"state": "success"}) is None
    assert final_event_from_state({"state": "success", "text": "   "}) is None
    assert final_event_from_state({"state": "success", "text": "hi", "recovery_action": True}) is None


def test_final_event_carries_confirmation_truthfully():
    confirmed = final_event_from_state({
        "state": "success", "text": "ship it", "session_id": "abc", "injection_confirmed": True,
    })
    assert confirmed is not None
    assert confirmed.kind == KIND_UTTERANCE_FINAL
    assert confirmed.text == "ship it"
    assert confirmed.confirmed is True

    unverified = final_event_from_state({
        "state": "unverified", "text": "maybe", "injection_confirmed": False,
    })
    assert unverified is not None and unverified.confirmed is False


def test_cancelled_sessions_end_and_produce_no_final():
    payload = {"state": "cancelled", "session_id": "s1"}
    assert is_session_ended(payload) is True
    assert final_event_from_state(payload) is None
    kinds = [event.kind for event in events_from_state(payload)]
    assert kinds == [KIND_SESSION_ENDED]


def test_success_payload_yields_one_final_event():
    events = events_from_state({"state": "success", "text": "done", "injection_confirmed": True})
    assert [event.kind for event in events] == [KIND_UTTERANCE_FINAL]


def test_event_rejects_unknown_kind_and_hides_text():
    with pytest.raises(ValueError):
        SpeechEvent(kind="not_a_kind")
    partial = SpeechEvent(kind=KIND_PARTIAL_TEXT, text="half")
    assert partial.to_dict()["text"] == "half"
    ended = SpeechEvent(kind=KIND_SESSION_ENDED, text="leak")
    assert ended.to_dict()["text"] == ""


if __name__ == "__main__":
    import os
    sys.exit(int(pytest.main([__file__, "-q"])))
