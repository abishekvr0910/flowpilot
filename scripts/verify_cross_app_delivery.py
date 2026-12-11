"""Cross-app delivery matrix: real speech into every editor and terminal on this PC.

A recorded clip is played into ``CABLE Input``. The packaged FlowPilot.exe, isolated
from the user's profile and pinned to ``CABLE Output``, records it, transcribes it, and
delivers it into the focused target. Each target is read back independently:

| Target | Readback |
|---|---|
| Notepad | Window buffer |
| VS Code editor | File saved with Ctrl+S |
| Chrome textarea | Page copies the text into the window title |
| Word | Document text through COM |
| PowerShell / cmd, classic console and Windows Terminal | Console screen buffer, then Esc (never Enter) |
| Git Bash (mintty) | A bash ``read`` prompt writes the line to a file |

Nothing typed into a shell is ever executed. Before each trial a sentinel is placed on
the clipboard, so clipboard restoration is checked too; the user's own clipboard is
saved at the start and restored at the end.

Usage:
    python -X utf8 scripts/verify_cross_app_delivery.py [--only notepad,word] [--model base]
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import psutil  # noqa: E402
import win32api  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402
import win32process  # noqa: E402

from benchmarks.run_paired_head_to_head import (  # noqa: E402
    BUILTIN_TOOL_PROFILES,
    HotkeyDriver,
    _launch_isolated_flowpilot,
    find_audio_device_by_name,
    parse_hotkey_tokens,
    play_wav_to_device,
)
from engine import clipboard_snapshot as clipboard  # noqa: E402
from engine.evaluation_metrics import calculate_wer  # noqa: E402
from engine.text_injector import TextInjector  # noqa: E402

EVIDENCE_DIR = ROOT / "docs" / "testing" / "cross-app-evidence"
MANIFEST = ROOT / "docs" / "evaluation" / "EN_HI_TA_ML_REAL_VOICE_MANIFEST.json"
CLIPS = ("en-cv-007", "en-cv-009")
SENTINEL = "FLOWPILOT-CLIPBOARD-SENTINEL"
DELIVERY_WAIT_S = 9.0
#: Window titles carry this run's token, so a window left over from an earlier run can never
#: be mistaken for this run's target.
RUN_TOKEN = f"{os.getpid()}x{int(time.time()) % 1000000}"
GIT_MINTTY = Path(r"C:\Program Files\Git\usr\bin\mintty.exe")
GIT_BASH = Path(r"C:\Program Files\Git\usr\bin\bash.exe")


# --------------------------------------------------------------------------- #
# window helpers
# --------------------------------------------------------------------------- #

def windows_of(pred: Callable[[int], bool]) -> List[int]:
    found: List[int] = []

    def cb(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and pred(hwnd):
            found.append(hwnd)
        return True

    win32gui.EnumWindows(cb, None)
    return found


def wait_window(pred: Callable[[int], bool], timeout: float = 20.0) -> Optional[int]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        hits = windows_of(pred)
        if hits:
            return hits[0]
        time.sleep(0.25)
    return None


def title_has(token: str) -> Callable[[int], bool]:
    return lambda h: token in (win32gui.GetWindowText(h) or "")


def run_marker(base: str) -> str:
    return f"{base}_{RUN_TOKEN}"


def pid_of(hwnd: int) -> int:
    return win32process.GetWindowThreadProcessId(hwnd)[1]


def focus(hwnd: int) -> bool:
    TextInjector._safe_set_foreground(hwnd)
    time.sleep(0.4)
    return win32gui.GetForegroundWindow() == hwnd


def tap(vks: List[int]) -> None:
    HotkeyDriver().tap(vks)


def tap_into(hwnd: Optional[int], vks: List[int]) -> bool:
    """Press keys only while ``hwnd`` verifiably holds the foreground; never into another app."""
    if not hwnd or not focus(hwnd) or win32gui.GetForegroundWindow() != hwnd:
        return False
    tap(vks)
    return True


def classify_focus(samples: List[int], target_hwnd: int, flowpilot_pids, pid_of=pid_of) -> str:
    """'kept', 'lost-to-flowpilot' (a product failure) or 'desktop-in-use' (another app in front)."""
    others = [h for h in samples if h != target_hwnd]
    if not others:
        return "kept"
    if any(h and pid_of(h) in flowpilot_pids for h in others):
        return "lost-to-flowpilot"
    if any(h for h in others):  # another app's window; a blank sample is its focus change
        return "desktop-in-use"
    return "lost-to-flowpilot"  # only blank samples: nothing else explains the lost focus


def process_tree_pids(pid: int) -> set:
    try:
        proc = psutil.Process(pid)
        return {pid} | {c.pid for c in proc.children(recursive=True)}
    except psutil.Error:
        return {pid}


def stop_process_tree(pid: int) -> None:
    for p in sorted(process_tree_pids(pid), reverse=True):
        try:
            psutil.Process(p).kill()
        except psutil.Error:
            pass


def close_window(hwnd: Optional[int]) -> None:
    if hwnd and win32gui.IsWindow(hwnd):
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)


READ_CONSOLE = r'''
import ctypes, json, sys
from ctypes import wintypes
k = ctypes.windll.kernel32
k.FreeConsole()
if not k.AttachConsole(int(sys.argv[1])):
    print(json.dumps({"error": f"AttachConsole failed {ctypes.GetLastError()}"})); sys.exit(0)
h = k.CreateFileW("CONOUT$", 0xC0000000, 3, None, 3, 0, None)
class COORD(ctypes.Structure): _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]
class RECT(ctypes.Structure): _fields_ = [("L", ctypes.c_short), ("T", ctypes.c_short), ("R", ctypes.c_short), ("B", ctypes.c_short)]
class INFO(ctypes.Structure): _fields_ = [("size", COORD), ("cursor", COORD), ("attr", wintypes.WORD), ("win", RECT), ("max", COORD)]
info = INFO(); k.GetConsoleScreenBufferInfo(h, ctypes.byref(info))
lines = []
for y in range(max(0, info.cursor.Y - 6), info.cursor.Y + 1):
    buf = ctypes.create_unicode_buffer(info.size.X); n = wintypes.DWORD()
    k.ReadConsoleOutputCharacterW(h, buf, info.size.X, COORD(0, y), ctypes.byref(n))
    lines.append(buf.value.rstrip())
print(json.dumps({"lines": lines}))
'''


def read_console(shell_pid: int) -> str:
    out = subprocess.run([sys.executable, "-c", READ_CONSOLE, str(shell_pid)], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", timeout=20,
                         creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        data = json.loads(out.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return ""
    return "\n".join(data.get("lines", []))


def find_shell(name: str, marker: str, timeout: float = 20.0) -> Optional[int]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for proc in psutil.process_iter(["name", "cmdline", "pid"]):
            try:
                if proc.info["name"] and proc.info["name"].lower() == name and marker in " ".join(proc.info["cmdline"] or []):
                    return proc.info["pid"]
            except (psutil.Error, TypeError):
                continue
        time.sleep(0.25)
    return None


# --------------------------------------------------------------------------- #
# targets
# --------------------------------------------------------------------------- #

@dataclass
class Target:
    name: str
    hwnd: Optional[int] = None
    readback: Callable[[], str] = lambda: ""
    finish: Callable[[], None] = lambda: None
    cleanup: Callable[[], None] = lambda: None
    reset: Callable[[], None] = lambda: None  # clear per-trial capture state
    started_pids: List[int] = field(default_factory=list)


def target_notepad(work: Path) -> Target:
    from notepad_harness import cleanup_test_fixture, open_test_notepad
    hwnd, process, fixture = open_test_notepad()
    return Target("Notepad", hwnd,
                  readback=lambda: TextInjector.read_window_buffer(hwnd) or "",
                  cleanup=lambda: cleanup_test_fixture(fixture, hwnd=hwnd, process=process))


def target_vscode(work: Path) -> Target:
    path = work / "vscode-target.txt"
    path.write_text("", encoding="utf-8")
    subprocess.Popen(["cmd", "/c", "code", "--new-window", str(path)], creationflags=subprocess.CREATE_NO_WINDOW)
    hwnd = wait_window(title_has("vscode-target.txt"), 40)
    time.sleep(2.5)

    def finish():
        focus(hwnd)
        tap([0x11, 0x53])  # Ctrl+S
        time.sleep(1.2)

    return Target("VS Code editor", hwnd, readback=lambda: path.read_text(encoding="utf-8", errors="replace"),
                  finish=finish, cleanup=lambda: close_window(hwnd))


def target_chrome(work: Path) -> Target:
    page = work / "chrome-target.html"
    page.write_text(
        "<!doctype html><title>FPCAP-CHROME</title>"
        "<textarea id=t autofocus style='width:90vw;height:80vh'></textarea>"
        "<script>const t=document.getElementById('t');"
        "t.addEventListener('input',()=>{document.title='FPCAP:'+t.value});t.focus();</script>",
        encoding="utf-8")
    chrome = next((p for p in (Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
                               Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe")) if p.is_file()), None)
    subprocess.Popen([str(chrome), "--new-window", f"--app={page.as_uri()}"])
    hwnd = wait_window(title_has("FPCAP-CHROME"), 30)
    time.sleep(1.5)

    def readback():
        title = win32gui.GetWindowText(hwnd) if hwnd else ""
        return title.split("FPCAP:", 1)[1] if "FPCAP:" in title else ""

    return Target("Chrome textarea", hwnd, readback=readback, cleanup=lambda: close_window(hwnd))


def target_word(work: Path) -> Target:
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    word = win32com.client.DispatchEx("Word.Application")
    word.Visible = True
    doc = word.Documents.Add()
    word.Activate()
    time.sleep(1.5)
    try:
        hwnd = int(doc.ActiveWindow.Hwnd)  # the window of the document this run created
    except Exception:
        hwnd = None
    if not hwnd or not win32gui.IsWindow(hwnd):
        caption = str(doc.ActiveWindow.Caption)
        hwnd = wait_window(lambda h: win32gui.GetClassName(h) == "OpusApp"
                           and caption in (win32gui.GetWindowText(h) or ""), 20)

    def cleanup():
        try:
            doc.Close(SaveChanges=0)
            word.Quit()
        except Exception:
            pass

    return Target("Word", hwnd, readback=lambda: str(doc.Content.Text), cleanup=cleanup)


def _console_target(name: str, launcher: List[str], shell: str, marker: str, by_title: Optional[str]) -> Target:
    proc = subprocess.Popen(launcher)
    shell_pid = find_shell(shell, marker)
    time.sleep(2.0)
    if by_title:
        hwnd = wait_window(title_has(by_title), 20)
    else:
        hwnd = wait_window(lambda h: pid_of(h) == proc.pid, 20)

    def cleanup():
        if hwnd and win32gui.IsWindow(hwnd):
            tap_into(hwnd, [0x1B])  # Esc clears the prompt line; nothing is ever submitted
        for pid in (shell_pid, proc.pid):
            try:
                if pid:
                    psutil.Process(pid).kill()
            except psutil.Error:
                pass
        close_window(hwnd)

    return Target(name, hwnd, readback=lambda: read_console(shell_pid) if shell_pid else "",
                  finish=lambda: None, cleanup=cleanup)


def target_conhost_powershell(work: Path) -> Target:
    m = run_marker("FPCAP_PS_CLASSIC")
    return _console_target("PowerShell (classic console)",
                           ["conhost.exe", "powershell.exe", "-NoLogo", "-NoProfile", "-NoExit", "-Command",
                            f"$host.UI.RawUI.WindowTitle='{m}'"], "powershell.exe", m, m)


def target_conhost_cmd(work: Path) -> Target:
    m = run_marker("FPCAP_CMD_CLASSIC")
    return _console_target("cmd (classic console)", ["conhost.exe", "cmd.exe", "/k", f"title {m}"], "cmd.exe", m, m)


def target_wt_powershell(work: Path) -> Target:
    m = run_marker("FPCAP_PS_WT")
    return _console_target("PowerShell (Windows Terminal)",
                           ["wt.exe", "-w", "new", "--title", m, "--suppressApplicationTitle",
                            "powershell.exe", "-NoLogo", "-NoProfile", "-NoExit", "-Command", f"Write-Host {m}"],
                           "powershell.exe", m, m)


def target_wt_cmd(work: Path) -> Target:
    m = run_marker("FPCAP_CMD_WT")
    return _console_target("cmd (Windows Terminal)",
                           ["wt.exe", "-w", "new", "--title", m, "--suppressApplicationTitle", "cmd.exe", "/k", f"echo {m}"],
                           "cmd.exe", m, m)


def target_git_bash(work: Path) -> Target:
    out = work / "gitbash-line.txt"
    m = run_marker("FPCAP_GITBASH")
    script = f"while read -r line; do printf '%s' \"$line\" > '{out.as_posix()}'; done"
    proc = subprocess.Popen([str(GIT_MINTTY), "-t", m, str(GIT_BASH), "--noprofile", "--norc", "-c", script])
    hwnd = wait_window(title_has(m), 20)
    time.sleep(1.5)

    def finish():
        if tap_into(hwnd, [0x0D]):  # Enter submits to `read` only; no shell command runs
            time.sleep(1.0)

    def cleanup():
        # mintty hands its window to a new process, so stop that one and the read loop too.
        pids = {proc.pid}
        if hwnd and win32gui.IsWindow(hwnd):
            pids.add(pid_of(hwnd))
        for p in psutil.process_iter(["cmdline"]):
            try:
                if out.as_posix() in " ".join(p.info["cmdline"] or []):
                    pids.add(p.pid)
            except (psutil.Error, TypeError):
                continue
        for pid in pids:
            try:
                psutil.Process(pid).kill()
            except psutil.Error:
                pass
        close_window(hwnd)

    return Target("Git Bash (mintty)", hwnd,
                  readback=lambda: out.read_text(encoding="utf-8", errors="replace") if out.exists() else "",
                  finish=finish, cleanup=cleanup,
                  reset=lambda: out.unlink(missing_ok=True))


TARGETS: Dict[str, Callable[[Path], Target]] = {
    "notepad": target_notepad,
    "vscode": target_vscode,
    "chrome": target_chrome,
    "word": target_word,
    "wt-powershell": target_wt_powershell,
    "wt-cmd": target_wt_cmd,
    "conhost-powershell": target_conhost_powershell,
    "conhost-cmd": target_conhost_cmd,
    "gitbash": target_git_bash,
}


# --------------------------------------------------------------------------- #
# trial
# --------------------------------------------------------------------------- #

def words(text: str) -> List[str]:
    return [w for w in (re.sub(r"[^\w'’-]", "", t).lower() for t in str(text).split()) if w]


def inserted_text(before: str, after: str) -> str:
    """Characters present in ``after`` but not in ``before`` (insertions and replacements)."""
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    return "".join(after[j1:j2] for op, _i1, _i2, j1, j2 in matcher.get_opcodes() if op in ("insert", "replace"))


def load_clips() -> List[dict]:
    items = {i["item_id"]: i for i in json.loads(MANIFEST.read_text(encoding="utf-8"))}
    return [{"id": cid, "path": (MANIFEST.parent / items[cid]["audio_file"]).resolve(),
             "reference": items[cid]["formatted_reference"]} for cid in CLIPS]


def run_trial(target: Target, clip: dict, playback: dict, hotkey: List[int], flowpilot_pids=frozenset()) -> dict:
    target.reset()
    before = target.readback()
    clipboard.write_text(SENTINEL, exclude_from_history=False)  # an ordinary user copy
    if not focus(target.hwnd):
        return {"target": target.name, "clip": clip["id"], "result": "FAILED", "detail": "could not focus target"}
    fg_samples: List[int] = []
    tap(hotkey)
    time.sleep(0.7)
    play_error: List[str] = []

    play_retries: List[str] = []

    def play():
        import sounddevice as sd
        for attempt in range(3):
            try:
                play_wav_to_device(clip["path"], playback)
                return
            except Exception as exc:  # recorded, then retried with a fresh PortAudio session
                play_retries.append(f"{type(exc).__name__}: {str(exc)[:120]}")
                try:
                    sd._terminate()
                    sd._initialize()
                except Exception:
                    pass
                time.sleep(0.2)
        play_error.append(play_retries[-1])

    player = threading.Thread(target=play, daemon=True)
    player.start()
    while player.is_alive():
        fg_samples.append(win32gui.GetForegroundWindow())
        time.sleep(0.05)
    time.sleep(0.4)
    tap(hotkey)
    t_stop = time.monotonic()
    deadline = t_stop + DELIVERY_WAIT_S
    while time.monotonic() < deadline:
        fg_samples.append(win32gui.GetForegroundWindow())
        time.sleep(0.1)
    focus_state = classify_focus(fg_samples, target.hwnd, flowpilot_pids)
    if focus_state == "desktop-in-use":
        # Someone else's window came to the front. Press nothing more, and do not score it.
        intruders = sorted({f"{h}:{win32gui.GetClassName(h) if h and win32gui.IsWindow(h) else '?'}"
                            for h in fg_samples if h != target.hwnd})
        return {"target": target.name, "clip": clip["id"], "result": "DESKTOP IN USE",
                "detail": "another application took the foreground during the trial",
                "foreground_intruders": intruders}
    target.finish()
    after = target.readback()
    added = inserted_text(before, after)
    ref, got = words(clip["reference"]), words(added)
    unspoken = [w for w in got if w not in set(ref)]
    wer = calculate_wer(clip["reference"], added.strip(), "en") if added.strip() else 1.0
    clip_after = clipboard.capture().text() or ""
    restored = clip_after == SENTINEL
    focus_kept = focus_state == "kept"
    intruders = sorted({f"{h}:{win32gui.GetClassName(h) if h and win32gui.IsWindow(h) else '?'}"
                        for h in fg_samples if h != target.hwnd})
    if play_error:
        return {"target": target.name, "clip": clip["id"], "result": "NOT RUN",
                "detail": f"audio playback failed: {play_error[0]}"}
    ok = bool(got) and wer <= 0.25 and not unspoken and focus_kept
    return {"target": target.name, "clip": clip["id"], "reference": clip["reference"],
            "delivered": added.strip()[:200], "wer": round(wer, 3), "unspoken": unspoken,
            "clipboard_restored": restored, "focus_kept": focus_kept,
            "foreground_intruders": intruders, "playback_retries": len(play_retries),
            "result": "PASS" if ok else "FAIL"}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", default="", help="comma-separated target keys")
    parser.add_argument("--model", default="base")
    parser.add_argument("--launch", choices=("exe", "source"), default="exe",
                        help="exe tests the packaged build; source runs desktop_app.py with console logs")
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)

    keys = [k for k in (args.only.split(",") if args.only else TARGETS) if k]
    capture = find_audio_device_by_name("CABLE Output", "input")
    playback = find_audio_device_by_name("CABLE Input", "output")
    if capture is None or playback is None:
        print("NOT RUN: VB-Cable not found")
        return 3
    if any(p.name().lower() == "flowpilot.exe" for p in psutil.process_iter(["name"])):
        print("NOT RUN: close the installed FlowPilot first (it holds the same shortcut)")
        return 3

    clips = load_clips()
    profile = BUILTIN_TOOL_PROFILES["flowpilot"]
    hotkey = parse_hotkey_tokens(profile.hotkey)
    user_clipboard = clipboard.capture()
    work = Path(tempfile.mkdtemp(prefix="flowpilot-crossapp-"))
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    results: List[dict] = []
    fp_proc, fp_dir = _launch_isolated_flowpilot(args.launch, capture, profile, "en", model=args.model)
    print(f"FlowPilot log: {fp_dir / 'runtime.log'}")
    try:
        time.sleep(4.0)
        for key in keys:
            target = None
            try:
                target = TARGETS[key](work)
                if not target.hwnd:
                    results.append({"target": key, "result": "NOT RUN", "detail": "target window did not appear"})
                    print(f"[NOT RUN] {key}: window did not appear")
                    continue
                for clip in clips:
                    # A copy the owner made since the last trial is theirs: restore that one at the end.
                    current = clipboard.capture()
                    if (current.text() or "") != SENTINEL:
                        user_clipboard = current
                    row = run_trial(target, clip, playback, hotkey, process_tree_pids(fp_proc.pid))
                    results.append(row)
                    print(f"[{row['result']:>4}] {row['target']:<30} {row.get('clip','')}  wer={row.get('wer')}  "
                          f"clipboard={row.get('clipboard_restored')}  focus={row.get('focus_kept')}  "
                          f"delivered={row.get('delivered','')!r}")
            except Exception as exc:
                results.append({"target": key, "result": "ERROR", "detail": f"{type(exc).__name__}: {exc}"})
                print(f"[ERROR] {key}: {type(exc).__name__}: {exc}")
            finally:
                if target is not None:
                    try:
                        target.cleanup()
                    except Exception as exc:
                        print(f"[cleanup] {key}: {exc}")
                time.sleep(1.0)
    finally:
        stop_process_tree(fp_proc.pid)
        current = clipboard.capture()
        if (current.text() or "") == SENTINEL:  # never overwrite a copy made after the last trial
            clipboard.write_snapshot(user_clipboard)

    passed = sum(1 for r in results if r["result"] == "PASS")
    trials = sum(1 for r in results if r["result"] in ("PASS", "FAIL"))
    in_use = sum(1 for r in results if r["result"] == "DESKTOP IN USE")
    report = {"timestamp": stamp, "model": args.model,
              "flowpilot": "dist/FlowPilot/FlowPilot.exe" if args.launch == "exe" else "desktop_app.py (source)",
              "audio_route": "CABLE Input -> CABLE Output (recorded clips; no physical microphone)",
              "passed": passed, "trials": trials, "not_scored_desktop_in_use": in_use, "results": results}
    out = EVIDENCE_DIR / f"{stamp}-cross-app.json"
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n{passed}/{trials} trials passed; {in_use} not scored (desktop in use). "
          f"Report: {out.relative_to(ROOT)}")
    return 0 if trials and passed == trials and not in_use else 1


if __name__ == "__main__":
    sys.exit(main())
