"""Live Windows acceptance run for the shareable theme overlay (phase 0-1).

Proves, with a real desktop, a real Notepad document, and the production code
path:

1. plain dictation still inserts text into Notepad before any theme exists;
2. a theme pack loads from disk and drives the overlay;
3. the reveal grows word by word on the delivered utterance;
4. showing the overlay never takes the foreground window away from Notepad;
5. a malformed pack is rejected and the working theme keeps rendering;
6. a new pack dropped into the installed folder is picked up without a restart.

Nothing here is a mock: the overlay is a real window, the screenshot is the real
compositor, and the text assertion reads the real Notepad buffer.

Usage:
    python -X utf8 scripts/verify_theme_overlay_live.py
    python -X utf8 scripts/verify_theme_overlay_live.py --keep-notepad
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

EVIDENCE_DIR = ROOT / "docs" / "testing" / "theme-overlay-evidence"

PHRASE_PLAIN = "the quick brown fox writes before any theme exists"
PHRASE_OVERLAY = "arcane words emerge in verdant light across the glass"


# --------------------------------------------------------------------------- #
# environment staging (must happen before importing engine/desktop modules)
# --------------------------------------------------------------------------- #

def stage_environment() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="flowpilot-theme-live-"))
    config = {
        "first_run_completed": True,
        "check_for_updates": False,
        "sound_effects_enabled": False,
        "smart_pause_during_calls": False,
        "save_history_text": False,
        "overlay_theme": "none",
        "hotkey_exclusive": True,
        "language": "en",
    }
    (tmp / "config.json").write_text(json.dumps(config), encoding="utf-8")
    os.environ["FLOWPILOT_CONFIG_FILE"] = str(tmp / "config.json")
    os.environ["FLOWPILOT_CONFIG_DIR"] = str(tmp)
    os.environ["FLOWPILOT_MUTEX_NAME"] = f"FlowPilot_ThemeLive_{os.getpid()}"
    os.environ["FLOWPILOT_PIPE_NAME"] = f"FlowPilot_ThemeLive_Pipe_{os.getpid()}"
    os.environ["FLOWPILOT_NO_POPUP"] = "1"
    os.environ.pop("FLOWPILOT_HEADLESS", None)
    os.environ.pop("QT_QPA_PLATFORM", None)
    return tmp


STAGE_DIR = stage_environment()

import win32gui  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from engine.text_injector import TextInjector  # noqa: E402
from engine.theme_loader import discover, installed_themes_dir  # noqa: E402
from notepad_harness import (  # noqa: E402
    cleanup_test_fixture,
    is_interactive_desktop,
    open_test_notepad,
)

RESULTS: list[tuple[str, str, str]] = []


def record(check: str, verdict: str, detail: str) -> None:
    RESULTS.append((check, verdict, detail))
    print(f"[{verdict:>7}] {check} — {detail}")


def pump(ms: int) -> None:
    app = QApplication.instance()
    deadline = time.monotonic() + ms / 1000.0
    while time.monotonic() < deadline:
        if app is not None:
            app.processEvents()
        time.sleep(0.004)


def ink_pixels(pixmap) -> int:
    """Count fully-opaque pixels: the revealed letters, not the panel behind them.

    The panel is drawn at alpha 236 and the border at 150, so a threshold of 250
    isolates text, which is painted at alpha 255.
    """
    image = pixmap.toImage().convertToFormat(QImage.Format_ARGB32)
    width, height = image.width(), image.height()
    if width == 0 or height == 0:
        return 0
    data = image.constBits()
    step = image.bytesPerLine()
    painted = 0
    for row in range(height):
        base = row * step
        for column in range(width):
            # BGRA little-endian: alpha is the 4th byte.
            if data[base + column * 4 + 3] >= 250:
                painted += 1
    return painted


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep-notepad", action="store_true")
    parser.add_argument("--desktop-shot", action="store_true",
                        help="also save a full-desktop screenshot (captures everything on screen; keep it private)")
    args = parser.parse_args()

    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")

    if not is_interactive_desktop():
        print("NOT RUN: no interactive Windows desktop attached.")
        return 3

    app = QApplication.instance() or QApplication(sys.argv)

    # ---- 1. plain dictation still reaches Notepad ------------------------ #
    hwnd, process, fixture = open_test_notepad()
    try:
        TextInjector._safe_set_foreground(hwnd)
        pump(250)
        result = TextInjector.inject_with_status(
            PHRASE_PLAIN,
            target_hwnd=hwnd,
            preserve_clipboard=True,
            verify_confirmation=True,
            expected_token="quick brown fox",
        )
        pump(400)
        buffer = TextInjector.read_window_buffer(hwnd) or ""
        inserted = PHRASE_PLAIN in buffer
        record(
            "plain insertion before any theme",
            "OBSERVED" if inserted else "FAILED",
            f"status={result.status.value}, buffer_contains_phrase={inserted}",
        )
        if not inserted:
            record("abort", "FAILED", "plain insertion path is broken; overlay numbers would be meaningless")
            return 1

        # ---- 2. start the real application ------------------------------ #
        from desktop_app import FlowPilotApp

        instance = FlowPilotApp(enforce_single_instance=False)
        if getattr(instance, "dashboard", None):
            instance.dashboard.hide()
        pump(300)

        # ---- 3. load the shipped theme through the production API -------- #
        instance._on_theme_selected("verdant-arcana")
        pump(150)
        active = instance._active_theme
        record(
            "theme pack discovery + selection",
            "OBSERVED" if active is not None and active.id == "verdant-arcana" else "FAILED",
            f"active={getattr(active, 'id', None)}, catalog={instance._theme_catalog.ids}",
        )
        if active is None:
            return 1

        # ---- 4. deliver the utterance, then watch focus and the reveal --- #
        TextInjector._safe_set_foreground(hwnd)
        pump(250)
        baseline = win32gui.GetForegroundWindow()
        before_exe = TextInjector.get_target_window_info(baseline)[2] if baseline else ""

        instance._handle_state_update({
            "state": "success",
            "text": PHRASE_OVERLAY,
            "session_id": "theme-live-1",
            "injection_confirmed": True,
            "notice": "Inserted & confirmed",
        })

        offsets = [40, 140, 240, 360, 520, 760]
        frames: list[tuple[int, Path, int, int]] = []
        foreground_samples: list[int] = []
        screen_shot = None
        start = time.monotonic()
        index = 0
        visible_at = None

        while True:
            app.processEvents()
            elapsed = (time.monotonic() - start) * 1000.0
            fg = win32gui.GetForegroundWindow()
            foreground_samples.append(fg)
            overlay = instance.theme_overlay
            if visible_at is None and overlay.isVisible():
                visible_at = elapsed

            if index < len(offsets) and elapsed >= offsets[index]:
                path = EVIDENCE_DIR / f"{stamp}-reveal-{int(elapsed):04d}ms.png"
                pixmap = overlay.grab()
                pixmap.save(str(path))
                reveal = getattr(overlay, "_reveal", None)
                shown_words = len(getattr(reveal, "words", []) or [])
                visible_words = reveal.visible_count(elapsed) if reveal is not None else 0
                frames.append((int(elapsed), path, ink_pixels(pixmap), visible_words))
                if index == 2 and args.desktop_shot:
                    shot = QApplication.primaryScreen().grabWindow(0)
                    screen_shot = EVIDENCE_DIR / f"{stamp}-desktop.png"
                    shot.save(str(screen_shot))
                index += 1

            if elapsed > 900:
                break
            time.sleep(0.008)

        overlay_was_visible = visible_at is not None
        record(
            "overlay shown for the delivered utterance",
            "OBSERVED" if overlay_was_visible else "FAILED",
            f"visible at ~{visible_at:.0f} ms, geometry={instance.theme_overlay.width()}x{instance.theme_overlay.height()}",
        )

        word_counts = [words for _, _, _, words in frames]
        inks = [ink for _, _, ink, _ in frames]
        active_reveal = getattr(instance.theme_overlay, "_reveal", None)
        total_words = len(getattr(active_reveal, "words", []) or [])
        words_grew = bool(word_counts) and word_counts[0] < word_counts[-1] and word_counts == sorted(word_counts)
        ink_grew = inks[-1] > inks[0]
        record(
            "word-by-word reveal progresses",
            "OBSERVED" if words_grew and ink_grew else "FAILED",
            "revealed words: "
            + " -> ".join(f"{offset}ms:{words}" for offset, _, _, words in frames)
            + "; text pixels: "
            + " -> ".join(f"{offset}ms:{ink}" for offset, _, ink, _ in frames)
            + f"; total={total_words}",
        )

        focus_kept = set(foreground_samples) == {baseline} and baseline == hwnd
        record(
            "foreground window never leaves Notepad",
            "OBSERVED" if focus_kept else "FAILED",
            f"samples={len(foreground_samples)}, distinct_foreground={sorted(set(foreground_samples))}, notepad={hwnd}, baseline_exe={before_exe}",
        )

        overlay_hwnd = int(instance.theme_overlay.winId())
        record(
            "overlay is a different HWND than Notepad and never foregrounded",
            "OBSERVED" if overlay_hwnd != hwnd and overlay_hwnd not in foreground_samples else "FAILED",
            f"overlay_hwnd={overlay_hwnd}, notepad_hwnd={hwnd}",
        )

        # ---- 5. malformed pack keeps the working theme ------------------- #
        broken_dir = installed_themes_dir() / "broken-pack"
        broken_dir.mkdir(parents=True, exist_ok=True)
        (broken_dir / "theme.json").write_text('{"schema_version": 1, "id": ', encoding="utf-8")
        instance._reload_themes()
        pump(80)
        retained = instance._active_theme is not None and instance._active_theme.id == "verdant-arcana"
        issue_count = len(instance._theme_catalog.issues)
        record(
            "malformed pack rejected, previous theme retained",
            "OBSERVED" if retained and issue_count >= 1 else "FAILED",
            f"active={getattr(instance._active_theme, 'id', None)}, issues={issue_count}, status='{instance.tray.theme_status_action.text()}'",
        )

        # ---- 6. a new pack appears without restart ----------------------- #
        new_pack = installed_themes_dir() / "mint-ink"
        new_pack.mkdir(parents=True, exist_ok=True)
        (new_pack / "theme.json").write_text(
            (ROOT / "themes" / "_template" / "theme.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        instance._reload_themes()
        pump(80)
        discovered = "mint-ink" in instance._theme_catalog.ids
        instance._on_theme_selected("mint-ink")
        pump(80)
        switched = instance._active_theme is not None and instance._active_theme.id == "mint-ink"
        instance._handle_state_update({
            "state": "success",
            "text": "a stranger made this theme in five minutes",
            "session_id": "theme-live-2",
            "injection_confirmed": True,
        })
        pump(320)
        contributor_frame = EVIDENCE_DIR / f"{stamp}-contributor-mint-ink.png"
        instance.theme_overlay.grab().save(str(contributor_frame))
        record(
            "new pack discovered and rendered without restart",
            "OBSERVED" if discovered and switched else "FAILED",
            f"discovered={discovered}, active={getattr(instance._active_theme, 'id', None)}, frame={contributor_frame.name}",
        )

        instance.theme_overlay.dismiss()
        pump(60)

        # ---- report ------------------------------------------------------ #
        summary = {
            "timestamp": stamp,
            "config_dir": str(STAGE_DIR),
            "evidence_dir": str(EVIDENCE_DIR),
            "frames": [
                {"offset_ms": o, "path": p.name, "text_pixels": ink, "visible_words": words}
                for o, p, ink, words in frames
            ],
            "desktop_screenshot": screen_shot.name if screen_shot else None,
            "results": [{"check": c, "verdict": v, "detail": d} for c, v, d in RESULTS],
        }
        (EVIDENCE_DIR / f"{stamp}-report.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8"
        )
        print(f"\nEvidence written to {EVIDENCE_DIR}")

        failed = [row for row in RESULTS if row[1] == "FAILED"]
        print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks OBSERVED, {len(failed)} failed")

        # Ordered teardown. It must happen from inside the running event loop:
        # quitting before ``app.exec()`` faults at process exit in this environment
        # (reproduced on unmodified HEAD), while the in-loop path exits cleanly.
        try:
            instance.theme_overlay.dismiss()
            instance.theme_overlay.close()
        except Exception as exc:
            print(f"[teardown] overlay: {exc}")
        QTimer.singleShot(120, instance.quit)
        instance.run()
        return 0 if not failed else 1

    finally:
        if not args.keep_notepad:
            try:
                cleanup_test_fixture(fixture, hwnd=hwnd, process=process)
            except Exception as exc:
                print(f"[cleanup] {exc}")


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.exit(code)
