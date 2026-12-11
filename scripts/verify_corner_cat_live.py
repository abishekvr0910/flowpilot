"""Live Windows acceptance run for the Corner Cat perch (overlay phase 2).

Real audio, real engine, real Notepad: a recorded English clip is played into
``CABLE Input``; FlowPilot records from ``CABLE Output`` with its production
recorder, transcribes with the local Whisper model, injects into a dedicated
Notepad document, and the overlay reacts only through the engine's state
payloads. The only thing not exercised is a physical microphone.

Checks:
1. the cat perches (asleep) beside the companion once the theme is on;
2. it wakes while speech is playing;
3. the spoken utterance reaches Notepad;
4. the cat hops exactly once for that utterance;
5. a silent dictation never hops;
6. after the words fade the cat is back on its perch;
7. the foreground window never leaves Notepad and the overlay is never foreground.

Usage:
    python -X utf8 scripts/verify_corner_cat_live.py [--clip private/corpus/en/en-cv-007.wav]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

EVIDENCE_DIR = ROOT / "docs" / "testing" / "theme-overlay-evidence"
DEFAULT_CLIP = ROOT / "private" / "corpus" / "en" / "en-cv-007.wav"
CLIP_EXPECTED_WORD = "claim"  # en-cv-007: "No one else could claim that."
FINISH_TIMEOUT_S = 45.0


def stage_environment() -> tuple[Path, dict, dict]:
    from benchmarks.run_paired_head_to_head import find_audio_device_by_name
    from engine.audio_devices import build_device_selection

    capture = find_audio_device_by_name("CABLE Output", "input")
    playback = find_audio_device_by_name("CABLE Input", "output")
    if capture is None or playback is None:
        raise SystemExit("NOT RUN: VB-Cable 'CABLE Input'/'CABLE Output' not found.")

    tmp = Path(tempfile.mkdtemp(prefix="flowpilot-cat-live-"))
    config = {
        "first_run_completed": True,
        "check_for_updates": False,
        "sound_effects_enabled": False,
        "smart_pause_during_calls": False,
        "save_history_text": False,
        "overlay_theme": "corner-cat",
        "hotkey_exclusive": True,
        "language": "en",
        "local_model_size": "base",
        "audio_input_selection": build_device_selection(int(capture["index"])),
    }
    (tmp / "config.json").write_text(json.dumps(config), encoding="utf-8")
    os.environ["FLOWPILOT_CONFIG_FILE"] = str(tmp / "config.json")
    os.environ["FLOWPILOT_CONFIG_DIR"] = str(tmp)
    os.environ["FLOWPILOT_THEMES_DIR"] = str(tmp / "themes")
    os.environ["FLOWPILOT_MUTEX_NAME"] = f"FlowPilot_CatLive_{os.getpid()}"
    os.environ["FLOWPILOT_PIPE_NAME"] = f"FlowPilot_CatLive_Pipe_{os.getpid()}"
    os.environ["FLOWPILOT_NO_POPUP"] = "1"
    os.environ.pop("FLOWPILOT_HEADLESS", None)
    os.environ.pop("QT_QPA_PLATFORM", None)
    return tmp, capture, playback


STAGE_DIR, CAPTURE, PLAYBACK = stage_environment()

import psutil  # noqa: E402
import win32gui  # noqa: E402
import win32process  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from benchmarks.run_paired_head_to_head import play_wav_to_device  # noqa: E402
from engine.text_injector import TextInjector  # noqa: E402
from notepad_harness import cleanup_test_fixture, is_interactive_desktop, open_test_notepad  # noqa: E402

RESULTS: list[tuple[str, str, str]] = []


def record(check: str, ok: bool, detail: str) -> None:
    verdict = "OBSERVED" if ok else "FAILED"
    RESULTS.append((check, verdict, detail))
    print(f"[{verdict:>8}] {check} — {detail}")


def pump(ms: float) -> None:
    app = QApplication.instance()
    deadline = time.monotonic() + ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.004)


class Watch:
    """Samples foreground and engine states while the app runs."""

    def __init__(self, instance):
        self.instance = instance
        self.foreground: list[int] = []
        self.transitions: list[tuple[float, int, int, str]] = []  # (ms, hwnd, pid, exe)
        self._start = time.monotonic()
        self.states: list[str] = []
        self.hop_grants: list[tuple[str, bool]] = []
        self.delivered: list[str] = []
        instance.bridge.state_changed.connect(self._on_state)
        behavior = instance.theme_overlay.behavior
        original = behavior.on_final

        def counted(session_id, now_ms):
            granted = original(session_id, now_ms)
            self.hop_grants.append((session_id, granted))
            return granted

        behavior.on_final = counted

    def _on_state(self, payload: dict) -> None:
        state = str(payload.get("state", ""))
        if state != "audio_level":
            self.states.append(state)
        if state in ("pasted", "success", "unverified") and payload.get("text"):
            self.delivered.append(str(payload["text"]))

    def sample(self) -> None:
        hwnd = win32gui.GetForegroundWindow()
        if not self.foreground or self.foreground[-1] != hwnd:
            pid = win32process.GetWindowThreadProcessId(hwnd)[1] if hwnd else 0
            try:
                exe = psutil.Process(pid).name() if pid else ""
            except psutil.Error:
                exe = "?"
            self.transitions.append((round((time.monotonic() - self._start) * 1000.0), hwnd, pid, exe))
        self.foreground.append(hwnd)

    def run_for(self, ms: float) -> None:
        deadline = time.monotonic() + ms / 1000.0
        while time.monotonic() < deadline:
            QApplication.instance().processEvents()
            self.sample()
            time.sleep(0.01)

    def wait_finished(self, since: int) -> str:
        deadline = time.monotonic() + FINISH_TIMEOUT_S
        while time.monotonic() < deadline:
            QApplication.instance().processEvents()
            self.sample()
            seen = self.states[since:]
            for state in seen:
                if state in ("pasted", "success", "unverified", "cancelled", "error"):
                    return state
            # A session with no speech returns straight to idle without a final.
            if "idle" in seen[1:]:
                return "idle"
            time.sleep(0.01)
        return "timeout"


def _words(text: str) -> list[str]:
    return [w.strip(".,!?;:\"'").lower() for w in str(text).split() if w.strip(".,!?;:\"'")]


def clip_reference(clip: Path) -> str:
    """Reference transcript for a corpus clip, from the real-voice manifest."""
    manifest = ROOT / "docs" / "evaluation" / "EN_HI_TA_ML_REAL_VOICE_MANIFEST.json"
    try:
        for item in json.loads(manifest.read_text(encoding="utf-8")):
            if Path(item.get("audio_file", "")).name == clip.name:
                return str(item.get("formatted_reference", ""))
    except (OSError, ValueError):
        pass
    return ""


def dictate(instance, watch: Watch, clip: Path | None, silent_ms: float = 2500.0) -> dict:
    orchestrator = instance.orchestrator
    since = len(watch.states)
    orchestrator.toggle_dictation()
    watch.run_for(700)  # recorder opens; pre-roll

    awake_samples: list[bool] = []
    behavior = instance.theme_overlay.behavior
    awake_frame = None
    if clip is not None:
        worker = threading.Thread(target=play_wav_to_device, args=(clip, PLAYBACK), daemon=True)
        worker.start()
        while worker.is_alive():
            QApplication.instance().processEvents()
            watch.sample()
            awake = behavior.is_awake(instance.theme_overlay.now_ms())
            awake_samples.append(awake)
            if awake and awake_frame is None:
                awake_frame = instance.theme_overlay.grab()
            time.sleep(0.02)
        watch.run_for(400)
    else:
        watch.run_for(silent_ms)
        awake_samples.append(behavior.is_awake(instance.theme_overlay.now_ms()))

    orchestrator.toggle_dictation()
    end_state = watch.wait_finished(since)
    return {"end_state": end_state, "awake_samples": awake_samples, "awake_frame": awake_frame,
            "states": watch.states[since:]}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--clip", type=Path, default=DEFAULT_CLIP)
    parser.add_argument("--keep-notepad", action="store_true")
    parser.add_argument("--desktop-shot", action="store_true",
                        help="also save a full-desktop screenshot (captures everything on screen; keep it private)")
    args = parser.parse_args()

    if not is_interactive_desktop():
        print("NOT RUN: no interactive Windows desktop attached.")
        return 3
    clip = args.clip if args.clip.is_absolute() else ROOT / args.clip
    if not clip.is_file():
        print(f"NOT RUN: clip not found: {clip}")
        return 3

    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    app = QApplication.instance() or QApplication(sys.argv)
    frames: dict[str, str] = {}

    def save(name: str, pixmap) -> None:
        if pixmap is None:
            return
        path = EVIDENCE_DIR / f"{stamp}-cat-{name}.png"
        pixmap.save(str(path))
        frames[name] = path.name

    hwnd, process, fixture = open_test_notepad()
    try:
        from desktop_app import FlowPilotApp

        instance = FlowPilotApp(enforce_single_instance=False)
        if getattr(instance, "dashboard", None):
            instance.dashboard.hide()
        overlay = instance.theme_overlay
        watch = Watch(instance)
        pump(1500)  # model warm-up and HUD placement

        # ---- 1. perch asleep -------------------------------------------- #
        TextInjector._safe_set_foreground(hwnd)
        pump(300)
        active = getattr(instance._active_theme, "id", None)
        asleep = overlay.behavior.is_sleeping(overlay.now_ms())
        save("perch-asleep", overlay.grab())
        record("cat perches asleep once the theme is on",
               active == "corner-cat" and overlay.is_perching and asleep,
               f"active={active}, perching={overlay.is_perching}, asleep={asleep}, "
               f"hud_visible={instance.hud.isVisible()}, size={overlay.width()}x{overlay.height()}")

        # ---- 2-4. spoken dictation ---------------------------------------- #
        TextInjector._safe_set_foreground(hwnd)
        pump(250)
        baseline_fg = win32gui.GetForegroundWindow()
        hops_before = len(watch.hop_grants)
        spoken = dictate(instance, watch, clip)
        save("awake", spoken["awake_frame"])
        pump(260)
        save("caption-hop", overlay.grab())
        if args.desktop_shot:
            desktop_path = EVIDENCE_DIR / f"{stamp}-cat-desktop.png"
            QApplication.primaryScreen().grabWindow(0).save(str(desktop_path))
            frames["desktop"] = desktop_path.name

        awake_ratio = (sum(spoken["awake_samples"]) / len(spoken["awake_samples"])) if spoken["awake_samples"] else 0.0
        record("cat wakes while speech plays", awake_ratio >= 0.5,
               f"awake in {sum(spoken['awake_samples'])}/{len(spoken['awake_samples'])} samples during playback")

        pump(300)
        buffer = TextInjector.read_window_buffer(hwnd) or ""
        delivered = CLIP_EXPECTED_WORD in buffer.lower()
        record("spoken utterance reaches Notepad",
               spoken["end_state"] in ("pasted", "success", "unverified") and delivered,
               f"end_state={spoken['end_state']}, states={spoken['states']}, buffer={buffer.strip()[:120]!r}")

        reference = clip_reference(clip)
        delivered_text = watch.delivered[-1] if watch.delivered else ""
        unspoken = [w for w in _words(delivered_text) if w not in set(_words(reference))]
        record("delivered text holds no words the speaker did not say",
               bool(reference) and bool(delivered_text) and not unspoken,
               f"delivered={delivered_text!r}, reference={reference!r}, unspoken={unspoken}")

        grants = watch.hop_grants[hops_before:]
        record("exactly one hop for the spoken utterance",
               sum(1 for _, granted in grants if granted) == 1,
               f"on_final calls={grants}")

        # ---- 6. back on the perch after the words fade -------------------- #
        hold = int(getattr(instance._active_theme, "hold_ms", 2200))
        pump(hold + 1800)
        save("perch-after", overlay.grab())
        record("back on the perch after the words fade", overlay.is_perching and not overlay.is_revealing,
               f"perching={overlay.is_perching}, revealing={overlay.is_revealing}")

        # ---- 5. silent dictation ------------------------------------------ #
        TextInjector._safe_set_foreground(hwnd)
        pump(250)
        buffer_before = TextInjector.read_window_buffer(hwnd) or ""
        hops_before = len(watch.hop_grants)
        silent = dictate(instance, watch, None)
        pump(800)
        buffer_after = TextInjector.read_window_buffer(hwnd) or ""
        silent_grants = watch.hop_grants[hops_before:]
        record("silent dictation never hops",
               not any(granted for _, granted in silent_grants) and not any(silent["awake_samples"]),
               f"end_state={silent['end_state']}, states={silent['states']}, on_final calls={silent_grants}, "
               f"text_added={buffer_after[len(buffer_before):].strip()[:80]!r}")

        # ---- 7. focus safety ---------------------------------------------- #
        # (a) is what this change is responsible for: no FlowPilot window, the
        # overlay included, may ever become the foreground window.
        # (b) Notepad holding focus throughout can also be broken by the person
        # at the keyboard, so other processes are reported by name.
        own_pid = os.getpid()
        overlay_hwnd = int(overlay.winId())
        own = [t for t in watch.transitions if t[2] == own_pid]
        record("no FlowPilot window (overlay included) ever takes the foreground",
               not own and overlay_hwnd not in watch.foreground,
               f"samples={len(watch.foreground)}, overlay={overlay_hwnd}, own_pid_transitions={own}")
        others = [t for t in watch.transitions if t[1] != hwnd]
        record("Notepad holds the foreground for the whole run",
               baseline_fg == hwnd and not others,
               f"notepad={hwnd}, transitions(ms,hwnd,pid,exe)={watch.transitions}")

        failed = [row for row in RESULTS if row[1] == "FAILED"]
        summary = {
            "timestamp": stamp,
            "clip": str(clip.relative_to(ROOT)) if clip.is_relative_to(ROOT) else clip.name,
            "audio_route": {"playback": PLAYBACK.get("name"), "capture": CAPTURE.get("name")},
            "physical_microphone": False,
            "frames": frames,
            "results": [{"check": c, "verdict": v, "detail": d} for c, v, d in RESULTS],
        }
        (EVIDENCE_DIR / f"{stamp}-cat-report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks OBSERVED, {len(failed)} failed")
        print(f"Evidence: {EVIDENCE_DIR / (stamp + '-cat-report.json')}")

        # Teardown from inside the event loop (quitting before exec faults here).
        try:
            overlay.dismiss()
            overlay.close()
        except Exception as exc:
            print(f"[teardown] overlay: {exc}")
        QTimer.singleShot(150, instance.quit)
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
