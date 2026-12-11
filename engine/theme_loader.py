"""Theme pack discovery and validation.

A theme is a folder with a ``theme.json`` manifest. Packs are *data only*:
nothing here imports contributor code, opens a socket, or reads outside the
pack directory. That constraint is what makes "install a stranger's theme"
defensible, so it must not be relaxed for convenience.

Two roots are scanned:

- **bundled** — ``<repo>/themes`` (or ``<_MEIPASS>/themes`` in a frozen build)
- **installed** — ``<config dir>/themes``, i.e. ``~/.flowpilot/themes`` by
  default, overridable with ``FLOWPILOT_THEMES_DIR``

Duplicate-id rule (deterministic): **installed overrides bundled**, so a user
can fix a starter without editing the app. Within one root, folders are sorted
by name and the first pack that validates for an id wins; later ones are
reported as issues rather than silently skipped.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.config import get_config_dir

logger = logging.getLogger("FlowPilot.ThemeLoader")

SCHEMA_VERSION = 1

#: Effects implemented by ``ui/theme_renderer.py``. A manifest naming anything
#: else is rejected, so a pack can never reference a renderer that does not exist.
ALLOWED_EFFECTS = frozenset({"glow", "arcane_pulse", "plain"})

#: Procedural characters built into the app. Packs may reference one by id.
BUILTIN_CHARACTERS = frozenset({"verdigris", "corner-cat"})

MAX_MANIFEST_BYTES = 64 * 1024
MAX_PACKS = 64
MAX_ID_LEN = 41
MAX_NAME_LEN = 60
MAX_TEXT_PREVIEW = 400

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,%d}$" % (MAX_ID_LEN - 1))
_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass(frozen=True)
class WordStyle:
    """How emerged words are drawn."""

    effect: str = "glow"
    color: str = "#F5F7FA"
    accent: str = "#36CE84"
    glow_alpha: int = 90


@dataclass(frozen=True)
class ThemeManifest:
    """A validated, immutable theme."""

    schema_version: int
    id: str
    name: str
    words: WordStyle
    reveal_word_ms: int
    hold_ms: int
    character: str
    source: str
    path: Path

    @property
    def is_bundled(self) -> bool:
        return self.source == "bundled"


@dataclass(frozen=True)
class ThemeIssue:
    """A pack that could not be used, with a message safe to show a user."""

    path: Path
    message: str

    def describe(self) -> str:
        return f"{self.path.name}: {self.message}"


@dataclass(frozen=True)
class ThemeCatalog:
    """Result of one discovery pass."""

    themes: Tuple[ThemeManifest, ...] = ()
    issues: Tuple[ThemeIssue, ...] = ()
    roots: Tuple[Tuple[str, str], ...] = ()

    def get(self, theme_id: str) -> Optional[ThemeManifest]:
        for theme in self.themes:
            if theme.id == theme_id:
                return theme
        return None

    @property
    def ids(self) -> Tuple[str, ...]:
        return tuple(theme.id for theme in self.themes)

    def describe_roots(self) -> str:
        return "; ".join(f"{kind}: {path}" for kind, path in self.roots)


# --------------------------------------------------------------------------- #
# Roots
# --------------------------------------------------------------------------- #

def bundled_themes_dir() -> Path:
    """Themes shipped inside the app or repository."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass) / "themes"
    return Path(__file__).resolve().parent.parent / "themes"


def installed_themes_dir() -> Path:
    """Writable per-user themes directory."""
    override = os.environ.get("FLOWPILOT_THEMES_DIR")
    if override:
        return Path(override)
    return get_config_dir() / "themes"


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #

def _clamp_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def _require_hex(block: Dict[str, Any], key: str, fallback: str) -> str:
    raw = block.get(key, fallback)
    if not isinstance(raw, str) or not _HEX_RE.match(raw):
        raise ValueError(f"words.{key} must be a #RRGGBB colour, got {raw!r}")
    return raw.upper()


def parse_manifest(raw: Dict[str, Any], path: Path, source: str) -> ThemeManifest:
    """Validate one decoded manifest. Raises ``ValueError`` with a readable message."""
    if not isinstance(raw, dict):
        raise ValueError("manifest must be a JSON object")

    schema = raw.get("schema_version")
    if schema != SCHEMA_VERSION:
        raise ValueError(f"unsupported schema_version {schema!r} (expected {SCHEMA_VERSION})")

    theme_id = raw.get("id")
    if not isinstance(theme_id, str) or not _ID_RE.match(theme_id):
        raise ValueError("id must be lowercase letters, digits or hyphens (2-41 chars)")

    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a non-empty string")
    name = _CONTROL_RE.sub("", name).strip()[:MAX_NAME_LEN]

    words_raw = raw.get("words", {})
    if not isinstance(words_raw, dict):
        raise ValueError("words must be an object")

    effect = words_raw.get("effect", "glow")
    if effect not in ALLOWED_EFFECTS:
        raise ValueError(
            f"unknown words.effect {effect!r}; allowed: {', '.join(sorted(ALLOWED_EFFECTS))}"
        )

    words = WordStyle(
        effect=effect,
        color=_require_hex(words_raw, "color", "#F5F7FA"),
        accent=_require_hex(words_raw, "accent", "#36CE84"),
        glow_alpha=_clamp_int(words_raw.get("glow_alpha", 90), 90, 0, 255),
    )

    reveal = raw.get("reveal", {})
    if not isinstance(reveal, dict):
        raise ValueError("reveal must be an object")
    reveal_word_ms = _clamp_int(reveal.get("word_ms", 55), 55, 10, 400)
    hold_ms = _clamp_int(reveal.get("hold_ms", 2200), 2200, 0, 15000)

    character = ""
    char_raw = raw.get("character", {})
    if isinstance(char_raw, dict):
        candidate = char_raw.get("renderer", "")
        if isinstance(candidate, str) and candidate:
            if candidate in BUILTIN_CHARACTERS:
                character = candidate
            else:
                # Forward compatible: a newer pack keeps its words, loses the character.
                logger.warning("Theme '%s' wants unknown character %r; text-only", theme_id, candidate)

    return ThemeManifest(
        schema_version=SCHEMA_VERSION,
        id=theme_id,
        name=name,
        words=words,
        reveal_word_ms=reveal_word_ms,
        hold_ms=hold_ms,
        character=character,
        source=source,
        path=path,
    )


def load_pack(pack_dir: Path, source: str) -> Tuple[Optional[ThemeManifest], Optional[ThemeIssue]]:
    """Load one folder. Never raises; returns exactly one of manifest or issue."""
    manifest_path = pack_dir / "theme.json"
    try:
        if not manifest_path.is_file():
            return None, ThemeIssue(pack_dir, "missing theme.json")
        size = manifest_path.stat().st_size
        if size > MAX_MANIFEST_BYTES:
            return None, ThemeIssue(pack_dir, f"theme.json is {size} bytes (limit {MAX_MANIFEST_BYTES})")
        with manifest_path.open("r", encoding="utf-8") as stream:
            raw = json.load(stream)
        return parse_manifest(raw, manifest_path, source), None
    except json.JSONDecodeError as exc:
        return None, ThemeIssue(pack_dir, f"invalid JSON at line {exc.lineno}: {exc.msg}")
    except UnicodeDecodeError:
        return None, ThemeIssue(pack_dir, "theme.json is not valid UTF-8")
    except ValueError as exc:
        return None, ThemeIssue(pack_dir, str(exc))
    except OSError as exc:
        return None, ThemeIssue(pack_dir, f"unreadable: {exc}")


# --------------------------------------------------------------------------- #
# Discovery
# --------------------------------------------------------------------------- #

def _iter_pack_dirs(root: Path) -> List[Path]:
    try:
        entries = sorted(
            (entry for entry in root.iterdir() if entry.is_dir()),
            key=lambda entry: entry.name.lower(),
        )
    except OSError:
        return []
    # Underscore-prefixed folders (``_template``) are documentation, not themes.
    return [entry for entry in entries if not entry.name.startswith(("_", "."))]


def discover(
    bundled: Optional[Path] = None,
    installed: Optional[Path] = None,
) -> ThemeCatalog:
    """Scan both roots and return a usable catalog. Never raises."""
    bundled_dir = bundled if bundled is not None else bundled_themes_dir()
    installed_dir = installed if installed is not None else installed_themes_dir()

    chosen: Dict[str, ThemeManifest] = {}
    issues: List[ThemeIssue] = []
    roots = (("bundled", str(bundled_dir)), ("installed", str(installed_dir)))

    scanned = 0
    # Bundled first, then installed: installed wins a duplicate id by overwriting.
    for source, root in (("bundled", bundled_dir), ("installed", installed_dir)):
        for pack_dir in _iter_pack_dirs(root):
            scanned += 1
            if scanned > MAX_PACKS:
                issues.append(ThemeIssue(root, f"stopped after {MAX_PACKS} packs"))
                break
            manifest, issue = load_pack(pack_dir, source)
            if issue is not None:
                issues.append(issue)
                continue
            assert manifest is not None
            existing = chosen.get(manifest.id)
            if existing is not None:
                if source == "installed" and existing.source == "bundled":
                    chosen[manifest.id] = manifest  # installed always wins the id
                    continue
                if source == "bundled" and existing.source == "installed":
                    continue
                issues.append(ThemeIssue(
                    pack_dir,
                    f"duplicate id '{manifest.id}' (keeping {existing.path.parent.name})",
                ))
                continue
            chosen[manifest.id] = manifest

    ordered = tuple(sorted(chosen.values(), key=lambda item: (item.source != "bundled", item.name.lower())))
    if issues:
        for issue in issues:
            logger.warning("Theme pack ignored — %s", issue.describe())
    return ThemeCatalog(themes=ordered, issues=tuple(issues), roots=roots)


def select(
    catalog: ThemeCatalog,
    requested_id: str,
    previous: Optional[ThemeManifest] = None,
) -> Tuple[Optional[ThemeManifest], str]:
    """Resolve the active theme, keeping the previous one if the request fails.

    Returns ``(manifest, message)``. An empty or ``"none"`` request disables the
    overlay deliberately and is not reported as an error.
    """
    requested = (requested_id or "").strip()
    if not requested or requested == "none":
        return None, "Overlay theme disabled"

    manifest = catalog.get(requested)
    if manifest is not None:
        return manifest, f"Theme: {manifest.name}"

    if previous is not None:
        return previous, f"Theme '{requested}' unavailable; staying on {previous.name}"
    return None, f"Theme '{requested}' unavailable; overlay stays off"


def preview_text(text: str, limit: int = MAX_TEXT_PREVIEW) -> str:
    """Bound text length for on-screen display without breaking words."""
    collapsed = " ".join(str(text).split())
    if len(collapsed) <= limit:
        return collapsed
    cut = collapsed[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut + "…"
