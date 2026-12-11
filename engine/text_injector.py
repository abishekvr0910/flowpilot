"""Feature 32: Verified text delivery and conservative recovery on Windows."""

import os
import sys
import time
import threading
import logging
from typing import Optional, Tuple, Dict, Any, List
import pyperclip
import psutil
from engine import clipboard_snapshot
from engine.clipboard_snapshot import ClipboardSnapshot
from engine.windows_integrity import target_has_higher_integrity

logger = logging.getLogger("FlowPilot.TextInjector")

from enum import Enum
from dataclasses import dataclass

try:
    import win32gui
    import win32con
    import win32api
    import win32process
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False

class InjectionStatus(str, Enum):
    """Authoritative truthfulness states for text injection."""
    CONFIRMED_INSERTED = "CONFIRMED_INSERTED"            # Physical presence confirmed in target buffer
    SENT_UNVERIFIED = "SENT_UNVERIFIED"                  # Keystrokes sent to verified focus; target buffer unreadable
    FAILED_RECOVERY_AVAILABLE = "FAILED_RECOVERY_AVAILABLE"  # Target lost or paste failed; text preserved in recovery
    CANCELLED = "CANCELLED"                              # Dictation session was cancelled
    ERROR = "ERROR"                                      # Technical exception occurred

@dataclass
class InjectionResult:
    """Structured result returned by TextInjector."""
    status: InjectionStatus
    chars_sent: int = 0
    target_hwnd: Optional[int] = None
    target_title: str = ""
    target_class: str = ""
    error_message: Optional[str] = None
    recovery_available: bool = True

    def __bool__(self) -> bool:
        """Backward-compatible boolean evaluation: True if sent or confirmed."""
        return self.status in (InjectionStatus.CONFIRMED_INSERTED, InjectionStatus.SENT_UNVERIFIED)

    def is_confirmed(self) -> bool:
        return self.status == InjectionStatus.CONFIRMED_INSERTED

KEYEVENTF_KEYUP_FLAG = 0x0002
KEYEVENTF_UNICODE_FLAG = 0x0004
_VK_SHIFT = 0x10
_VK_RETURN = 0x0D


def build_typing_events(text: str, use_virtual_keys: bool = False, vk_scan=None) -> List[Tuple[int, int, int]]:
    """Plan SendInput key events that type ``text`` as ``(vk, scan, flags)`` tuples.

    Unicode mode sends every character as KEYEVENTF_UNICODE (VK_PACKET) input.
    Virtual-key mode types each character the current layout can produce with its
    real key, plus Shift when needed, because PSReadLine in a classic console drops
    VK_PACKET input. Characters with no key, or that need Ctrl/Alt (AltGr), still
    go through Unicode input. Newlines become Enter.
    """
    if vk_scan is None:
        vk_scan = win32api.VkKeyScan if HAS_WIN32 else (lambda _ch: -1)
    events: List[Tuple[int, int, int]] = []
    for ch in text:
        if ch == "\r":
            continue
        if ch == "\n":
            events += [(_VK_RETURN, 0, 0), (_VK_RETURN, 0, KEYEVENTF_KEYUP_FLAG)]
            continue
        if use_virtual_keys:
            try:
                code = int(vk_scan(ch))
            except Exception:
                code = -1
            mods = (code >> 8) & 0xFF if code >= 0 else 0xFF
            vk = code & 0xFF if code >= 0 else 0
            if code >= 0 and vk not in (0, 0xFF) and not mods & 0x06:
                shift = bool(mods & 0x01)
                if shift:
                    events.append((_VK_SHIFT, 0, 0))
                events += [(vk, 0, 0), (vk, 0, KEYEVENTF_KEYUP_FLAG)]
                if shift:
                    events.append((_VK_SHIFT, 0, KEYEVENTF_KEYUP_FLAG))
                continue
        encoded = ch.encode("utf-16-le")
        for i in range(0, len(encoded), 2):
            unit = int.from_bytes(encoded[i:i + 2], "little")
            events += [(0, unit, KEYEVENTF_UNICODE_FLAG), (0, unit, KEYEVENTF_UNICODE_FLAG | KEYEVENTF_KEYUP_FLAG)]
    return events


class TextInjector:
    """
    High-reliability Windows text injector with authoritative truthfulness contracts.
    - Truthful result statuses: CONFIRMED_INSERTED vs SENT_UNVERIFIED vs FAILED_RECOVERY_AVAILABLE.
    - Focus-verified dispatch: aborts if active foreground switched away from target window.
    - Robust against Windows clipboard lock contention (retry loop with backoff).
    - Restores every clipboard format it can put back exactly, and only while the
      clipboard still holds its own write; content it cannot restore is left
      untouched and the text is delivered without the clipboard.
    - Verifies target window focus and uses AttachThreadInput / SwitchToThisWindow.
    - Handles terminal consoles and Unicode scripts cleanly.
    - Provides in-memory recovery buffer for instant manual re-copying.
    """

    last_injected_text: str = ""
    last_target_hwnd: Optional[int] = None
    last_target_title: str = ""
    _restore_lock = threading.Lock()
    _restore_timer: Optional[threading.Timer] = None
    # Clipboard formats captured before the paste staged the dictation.
    _original_clipboard: Optional[ClipboardSnapshot] = None
    # Sequence number of the dictation staged for the current paste.
    _last_copy_seq: Optional[int] = None
    # Sequence number of the most recent native clipboard write (any caller).
    _last_write_seq: Optional[int] = None
    #: Unassigned virtual key sent inside the Alt focus bypass so no window sees a lone Alt tap.
    MENU_MASK_VK = 0xE8

    # Active Windows delayed-render clipboard lease for consumer read-receipt timing.
    _active_clipboard_lease: Optional[Any] = None
    _restore_generation: int = 0
    _paste_in_flight_gen: Optional[int] = None
    _consumed_in_gen: Optional[int] = None

    CLIPBOARD_KEPT_MESSAGE = (
        "Your clipboard holds content FlowPilot can't put back exactly, so it was left untouched "
        "and this multi-line dictation was not pasted. Use Copy Last Dictation to paste it."
    )

    @classmethod
    def _is_flowpilot_window(cls, hwnd: Optional[int]) -> bool:
        """Determines if a window handle belongs to FlowPilot itself."""
        if not HAS_WIN32 or not hwnd or sys.platform != "win32":
            return False
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == os.getpid():
                return True
            title = win32gui.GetWindowText(hwnd).lower()
            if "flowpilot" in title:
                return True
        except Exception:
            pass
        return False

    # Performance-sensitive applications requiring extended clipboard hold and key dwell
    SLOW_APP_PROCESSES = {
        "slack.exe", "teams.exe", "ms-teams.exe", "discord.exe", "notion.exe",
        "outlook.exe", "winword.exe", "powerpnt.exe", "excel.exe", "whatsapp.exe",
        "code.exe", "cursor.exe", "devenv.exe", "pycharm64.exe", "idea64.exe",
        "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "obsidian.exe",
        "windowsterminal.exe", "wt.exe", "sublime_text.exe", "webstorm64.exe",
        "clion64.exe", "rider64.exe", "goland64.exe", "datagrip64.exe",
        "linear.exe", "superhuman.exe", "chatgpt.exe", "claude.exe", "telegram.exe",
        "signal.exe", "todoist.exe", "craft.exe", "onenote.exe"
    }

    REMOTE_APP_PROCESSES = {
        "mstsc.exe", "vncviewer.exe", "anydesk.exe", "teamviewer.exe", "vmware.exe",
        "virtualboxvm.exe", "putty.exe", "kitty.exe", "mobaxterm.exe", "wfica32.exe"
    }

    # Terminal emulators and shells requiring Shift+Insert to avoid raw Ctrl+V (^V) collisions
    TERMINAL_APP_PROCESSES = {
        "cmd.exe", "powershell.exe", "pwsh.exe", "windowsterminal.exe", "wt.exe",
        "conhost.exe", "alacritty.exe", "wezterm-gui.exe", "kitty.exe", "mintty.exe",
        "bash.exe", "wsl.exe"
    }

    # Custom synthetic event extra info signature ('FPLT' in ASCII = 0x46504C54)
    # Allows low-level keyboard hooks to identify FlowPilot's synthetic keystrokes.
    FLOWPILOT_SYNTHETIC_EXTRA_INFO = 0x46504C54

    @classmethod
    def _wait_for_physical_modifiers_release(cls, timeout_sec: float = 0.25) -> bool:
        """
        Polls GetAsyncKeyState to verify that physical modifier keys (Ctrl, Shift, Alt, Win)
        are released before dispatching synthetic paste (Ctrl+V / Shift+Insert).
        Prevents physical keys held by slow fingers from corrupting the paste into Ctrl+Alt+V or Ctrl+Shift+V.
        """
        if not HAS_WIN32 or sys.platform != "win32":
            return True
        try:
            t0 = time.perf_counter()
            modifiers = (
                win32con.VK_CONTROL, win32con.VK_LCONTROL, win32con.VK_RCONTROL,
                win32con.VK_MENU, win32con.VK_LMENU, win32con.VK_RMENU,  # Alt
                win32con.VK_SHIFT, win32con.VK_LSHIFT, win32con.VK_RSHIFT,
                win32con.VK_LWIN, win32con.VK_RWIN
            )
            while time.perf_counter() - t0 < timeout_sec:
                any_held = False
                for vk in modifiers:
                    if win32api.GetAsyncKeyState(vk) & 0x8000:
                        any_held = True
                        break
                if not any_held:
                    return True
                time.sleep(0.01)
            return False
        except Exception:
            return True

    @classmethod
    def _get_target_process_name(cls, hwnd: Optional[int]) -> str:
        """Determines process binary name for a given HWND."""
        if not HAS_WIN32 or not hwnd or sys.platform != "win32":
            return ""
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            return psutil.Process(pid).name().lower()
        except Exception:
            return ""

    @classmethod
    def get_target_window_info(cls, hwnd: Optional[int] = None) -> Tuple[int, str, str]:
        """
        Returns (hwnd, window_title, process_name) for the target or current foreground window.
        """
        if not HAS_WIN32 or sys.platform != "win32":
            return (0, "", "")
        try:
            target_hwnd = hwnd or win32gui.GetForegroundWindow() or 0
            title = win32gui.GetWindowText(target_hwnd) if target_hwnd else ""
            proc_name = cls._get_target_process_name(target_hwnd) if target_hwnd else ""
            return (target_hwnd, title, proc_name)
        except Exception:
            return (0, "", "")

    @classmethod
    def _get_clipboard_sequence_number(cls) -> Optional[int]:
        """Returns Win32 GetClipboardSequenceNumber() or fallback content hash integer on non-Windows."""
        if HAS_WIN32 and sys.platform == "win32":
            try:
                import ctypes
                return int(ctypes.windll.user32.GetClipboardSequenceNumber())
            except Exception:
                return None
        else:
            try:
                import hashlib
                clip = cls._safe_clipboard_paste() or ""
                return int(hashlib.sha256(clip.encode("utf-8", errors="ignore")).hexdigest()[:8], 16)
            except Exception:
                return None

    @classmethod
    def _uses_native_clipboard(cls) -> bool:
        return HAS_WIN32 and sys.platform == "win32"

    @classmethod
    def _safe_clipboard_copy(cls, text: str, max_retries: int = 8, retry_delay: float = 0.08) -> bool:
        """Copies text to the clipboard with retry backoff.

        On Windows the text and the history/cloud exclusion markers are written in one
        clipboard ownership operation, and the write's sequence number is recorded in
        ``_last_write_seq`` so a later restore can tell this write from a user copy.
        """
        last_error: Optional[BaseException] = None
        for attempt in range(max_retries):
            try:
                if cls._uses_native_clipboard():
                    seq = clipboard_snapshot.write_text(text)
                    if seq is not None:
                        cls._last_write_seq = seq
                        return True
                else:
                    pyperclip.copy(text)
                    return True
            except Exception as exc:
                last_error = exc
            if attempt < max_retries - 1:
                time.sleep(retry_delay * (attempt + 1))
        print(f"[Injector Warning] Clipboard copy failed after {max_retries} attempts"
              f"{f': {last_error}' if last_error else ''}")
        return False

    _DEFAULT_SAFE_CLIPBOARD_COPY = _safe_clipboard_copy.__func__

    @classmethod
    def _safe_clipboard_copy_is_default(cls) -> bool:
        return getattr(cls._safe_clipboard_copy, "__func__", None) is cls._DEFAULT_SAFE_CLIPBOARD_COPY

    @classmethod
    def _capture_clipboard(cls) -> Optional[ClipboardSnapshot]:
        """Capture the clipboard before staging a paste.

        Windows captures every restorable format. Other platforms keep text only, and
        return None when the clipboard cannot be read (paste proceeds without a restore).
        """
        if cls._uses_native_clipboard():
            return clipboard_snapshot.capture()
        text = cls._safe_clipboard_paste()
        return None if text is None else ClipboardSnapshot.from_text(text)

    @classmethod
    def _clipboard_still_ours(cls) -> bool:
        """True while the clipboard still holds the dictation staged for the last paste."""
        if cls._last_copy_seq is None:
            return False
        if cls._uses_native_clipboard():
            return clipboard_snapshot.current_sequence() == cls._last_copy_seq
        return cls._safe_clipboard_paste() == cls.last_injected_text

    @classmethod
    def _restore_clipboard(cls, snapshot: ClipboardSnapshot, expected_text: str,
                           expected_seq: Optional[int]) -> str:
        """Put the captured clipboard back unless the user copied something newer."""
        if cls._uses_native_clipboard():
            outcome = clipboard_snapshot.restore_if_unchanged(snapshot, expected_seq, expected_text)
            logger.info("Clipboard restore after paste: %s", outcome)
            return outcome
        current = cls._safe_clipboard_paste()
        if current is None or (current != expected_text and current.strip() != expected_text.strip()):
            return clipboard_snapshot.SKIPPED_NEWER_COPY
        cur_seq = cls._get_clipboard_sequence_number()
        if expected_seq is not None and cur_seq is not None and cur_seq != expected_seq:
            return clipboard_snapshot.SKIPPED_NEWER_COPY
        cls._safe_clipboard_copy(snapshot.text() or "")
        return clipboard_snapshot.RESTORED

    @classmethod
    def _deliver_without_clipboard(cls, text: str, target_hwnd: Optional[int], verify_confirmation: bool,
                                   expected_token: Optional[str], before_buffer: Optional[str]) -> InjectionResult:
        """Deliver text while leaving clipboard content FlowPilot cannot restore untouched.

        Single-line text is typed as Unicode keystrokes. Multi-line text is held for
        Copy Last instead, because Enter would send a chat message or submit a form.
        """
        cls.last_injected_text = text
        if "\n" in text or "\r" in text:
            return InjectionResult(
                status=InjectionStatus.FAILED_RECOVERY_AVAILABLE, target_hwnd=target_hwnd,
                error_message=cls.CLIPBOARD_KEPT_MESSAGE, recovery_available=True,
            )
        if not cls.inject_unicode_sendinput(text, target_hwnd):
            return InjectionResult(
                status=InjectionStatus.SENT_UNVERIFIED, target_hwnd=target_hwnd,
                error_message="Typing could not be confirmed. Check the target before retrying.",
                recovery_available=True,
            )
        if verify_confirmation and target_hwnd:
            check_val = expected_token if expected_token is not None else text.strip()
            if cls._verify_new_text_injected(check_val, target_hwnd, before_buffer, timeout=0.6):
                return InjectionResult(status=InjectionStatus.CONFIRMED_INSERTED,
                                       chars_sent=len(text), target_hwnd=target_hwnd)
        return InjectionResult(status=InjectionStatus.SENT_UNVERIFIED, chars_sent=len(text),
                               target_hwnd=target_hwnd)

    @classmethod
    def _close_active_clipboard_lease(cls, for_restore: bool = True) -> None:
        with cls._restore_lock:
            lease = cls._active_clipboard_lease
            cls._active_clipboard_lease = None
        if lease is not None:
            try:
                if for_restore:
                    lease.suppress_receipts()
                lease.close(for_restore=for_restore)
            except Exception:
                logger.debug("Clipboard lease cleanup failed", exc_info=True)

    @classmethod
    def _on_clipboard_consumed(cls, gen: int, updated_seq: int, text: str, quiet_sec: float) -> None:
        """Shorten clipboard hold to quiet period after consumer reads delayed format.

        Timing signal only: never changes InjectionStatus confirmation.
        """
        with cls._restore_lock:
            if gen != cls._restore_generation or cls._original_clipboard is None:
                return
            cls._last_copy_seq = updated_seq
            cls._consumed_in_gen = gen
            if cls._paste_in_flight_gen == gen:
                return
            if cls._restore_timer is not None:
                try:
                    cls._restore_timer.cancel()
                except Exception:
                    pass
                cls._restore_timer = None
            cls._schedule_clipboard_restore_locked(text, updated_seq, quiet_sec)

    @classmethod
    def _on_clipboard_ownership_lost(cls, gen: int) -> None:
        """Cancel pending restore if another app overwrote the clipboard."""
        with cls._restore_lock:
            if gen != cls._restore_generation:
                return
            if cls._restore_timer is not None:
                try:
                    cls._restore_timer.cancel()
                except Exception:
                    pass
                cls._restore_timer = None
            cls._original_clipboard = None
            cls._active_clipboard_lease = None

    @classmethod
    def _fallback_to_clipboard(cls, text: str) -> None:
        """Copies text to clipboard for manual recovery and cancels any clipboard restoration timer."""
        cls.last_injected_text = text
        with cls._restore_lock:
            cls._restore_generation += 1
            cls._original_clipboard = None
            if cls._restore_timer:
                try:
                    cls._restore_timer.cancel()
                except Exception:
                    pass
                cls._restore_timer = None
        cls._close_active_clipboard_lease(for_restore=True)
        cls._safe_clipboard_copy(text)

    @classmethod
    def _safe_clipboard_paste(cls, max_retries: int = 5, retry_delay: float = 0.05) -> Optional[str]:
        """Reads text from clipboard with retry backoff and lock recovery."""
        for attempt in range(max_retries):
            try:
                res = pyperclip.paste()
                if sys.platform == "win32":
                    try:
                        import ctypes
                        ctypes.windll.kernel32.SetLastError(0)
                    except Exception:
                        pass
                return res
            except Exception:
                if sys.platform == "win32":
                    try:
                        import ctypes
                        ctypes.windll.user32.CloseClipboard()
                        ctypes.windll.kernel32.SetLastError(0)
                    except Exception:
                        pass
                if attempt == max_retries - 1:
                    if sys.platform == "win32":
                        try:
                            import ctypes
                            ctypes.windll.kernel32.SetLastError(0)
                        except Exception:
                            pass
                    return None
                time.sleep(retry_delay * (attempt + 1))
        return None

    @classmethod
    def _safe_set_foreground(cls, hwnd: int) -> bool:
        """
        Forcefully foreground a window, tolerating background-window
        SetForegroundWindow restrictions across Windows 10 and 11.
        Uses the canonical AttachThreadInput recipe (caller thread + foreground
        thread + target thread) with Alt-key lock bypass and BringWindowToTop.
        """
        if not HAS_WIN32 or not hwnd or sys.platform != "win32":
            return False
        try:
            if win32gui.GetForegroundWindow() == hwnd:
                return True

            import ctypes
            try:
                ctypes.windll.user32.AllowSetForegroundWindow(-1)
            except Exception:
                pass
            try:
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            except Exception:
                pass

            fg = win32gui.GetForegroundWindow()
            fg_tid = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
            target_tid = win32process.GetWindowThreadProcessId(hwnd)[0] if hwnd else 0
            cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()

            pairs = []
            if fg_tid and fg_tid != cur_tid:
                pairs.append((cur_tid, fg_tid))
            if target_tid and target_tid != cur_tid:
                pairs.append((cur_tid, target_tid))
            if fg_tid and target_tid and fg_tid != target_tid and fg_tid != cur_tid:
                pairs.append((fg_tid, target_tid))

            attached = []
            for a, b in pairs:
                try:
                    win32process.AttachThreadInput(a, b, True)
                    attached.append((a, b))
                except Exception:
                    pass

            alt_pressed = False
            try:
                win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
                alt_pressed = True
                win32gui.BringWindowToTop(hwnd)
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass
            finally:
                if alt_pressed:
                    try:
                        # A lone Alt press and release opens the menu bar or Office's ribbon
                        # shortcuts in the newly focused window, which takes keyboard focus
                        # off the document. An unassigned key in between masks the tap.
                        extra = cls.FLOWPILOT_SYNTHETIC_EXTRA_INFO
                        win32api.keybd_event(cls.MENU_MASK_VK, 0, 0, extra)
                        win32api.keybd_event(cls.MENU_MASK_VK, 0, win32con.KEYEVENTF_KEYUP, extra)
                    except Exception:
                        pass
                    try:
                        win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
                    except Exception:
                        pass
                for a, b in reversed(attached):
                    try:
                        win32process.AttachThreadInput(a, b, False)
                    except Exception:
                        pass

            if win32gui.GetForegroundWindow() != hwnd:
                try:
                    ctypes.windll.user32.SwitchToThisWindow(hwnd, True)
                    win32gui.SetForegroundWindow(hwnd)
                except Exception:
                    pass

            return win32gui.GetForegroundWindow() == hwnd
        except Exception:
            return False

    @classmethod
    def _is_same_window_hierarchy(cls, hwnd1: int, hwnd2: int) -> bool:
        """Determines if two window handles share the same root ancestor window."""
        if not HAS_WIN32 or not hwnd1 or not hwnd2:
            return hwnd1 == hwnd2
        if hwnd1 == hwnd2:
            return True
        try:
            root1 = win32gui.GetAncestor(hwnd1, win32con.GA_ROOT) or hwnd1
            root2 = win32gui.GetAncestor(hwnd2, win32con.GA_ROOT) or hwnd2
            return root1 == root2
        except Exception:
            return False

    @classmethod
    def _resolve_verified_foreground(
        cls,
        target_hwnd: Optional[int],
        max_attempts: int = 5,
        delay: float = 0.02
    ) -> tuple[bool, int, Optional[str]]:
        """
        Verifies that target_hwnd (or a window within its root hierarchy) holds active foreground.
        Per Microsoft Win32 documentation, GetForegroundWindow() can return NULL (0) during an
        activation change. Treating 0 as permission to paste is unsafe as keystrokes will be
        misdirected or dropped.

        This method briefly polls (up to max_attempts * delay = 100ms) to allow transient activation
        changes to settle. If focus remains 0 or belongs to another application, it returns
        (False, current_fg, error_message).
        """
        if not HAS_WIN32 or sys.platform != "win32":
            return True, 0, None

        for _ in range(max_attempts):
            cur_fg = win32gui.GetForegroundWindow()
            if cur_fg != 0:
                if not target_hwnd or cur_fg == target_hwnd or cls._is_same_window_hierarchy(target_hwnd, cur_fg):
                    return True, cur_fg, None
                else:
                    return (
                        False,
                        cur_fg,
                        f"Active focus switched from HWND {target_hwnd} to {cur_fg}."
                    )
            time.sleep(delay)

        return (
            False,
            0,
            f"Active foreground window is unknown (0) after {max_attempts} checks ({max_attempts * delay * 1000:.0f}ms). "
            f"Activation change in progress or no foreground window; paste retained in recovery buffer."
        )

    @classmethod
    def re_copy_last(cls) -> bool:
        """Copies the last transcribed/injected text back into the system clipboard."""
        if cls.last_injected_text:
            return cls._safe_clipboard_copy(cls.last_injected_text)
        return False

    @classmethod
    def _find_edit_control(cls, hwnd: int) -> int:
        """Resolves the child edit control inside a window (e.g. Notepad, RichEdit) if present."""
        if not HAS_WIN32 or not hwnd or sys.platform != "win32":
            return hwnd
        found = []
        def enum_cb(child, _):
            try:
                cname = win32gui.GetClassName(child).lower()
                if any(x in cname for x in ("edit", "richedit", "document", "scintilla", "terminal", "textbox", "console", "renderwidget")):
                    found.append(child)
            except Exception:
                pass
            return True
        try:
            win32gui.EnumChildWindows(hwnd, enum_cb, None)
        except Exception:
            pass
        if not found:
            return hwnd
        # When an outer container matches (such as WinUI's NotepadTextBox wrapping
        # RichEditD2DPT), resolve the innermost leaf edit control that actually
        # owns document caret and responds to WM_GETTEXT.
        if len(found) > 1 and hasattr(win32gui, "IsChild"):
            try:
                leaves = [c for c in found if not any(win32gui.IsChild(c, other) for other in found if other != c)]
                if leaves:
                    return leaves[0]
            except Exception:
                pass
        return found[0]

    @classmethod
    def _is_password_target(cls, hwnd: Optional[int] = None) -> Tuple[bool, str]:
        """
        Detects whether the target window or focused control is a password or credential input.
        Defense against accidental dictation leakage into credential fields:
        1. Process identity (known password managers and credential brokers)
        2. Window title and class heuristics (credential dialogues, security prompts)
        3. Direct Win32 edit control styles (ES_PASSWORD, EM_GETPASSWORDCHAR)
        4. Microsoft UI Automation IsPassword property on the active focused element
        Returns (is_password, reason).
        """
        if not HAS_WIN32 or sys.platform != "win32":
            return False, ""

        target_hwnd = hwnd or win32gui.GetForegroundWindow() or 0
        if not target_hwnd or not win32gui.IsWindow(target_hwnd):
            return False, ""

        # 1. Known password managers and Windows security credential prompts
        proc_name = cls._get_target_process_name(target_hwnd)
        known_credential_procs = {
            "keepass.exe", "keepassxc.exe", "1password.exe", "bitwarden.exe",
            "lastpass.exe", "credentialuibroker.exe", "lockapp.exe", "consent.exe"
        }
        if proc_name in known_credential_procs:
            return True, f"Target application '{proc_name}' is a password manager or credential broker."

        # 2. Window title and class heuristics
        try:
            title = (win32gui.GetWindowText(target_hwnd) or "").lower()
            class_name = (win32gui.GetClassName(target_hwnd) or "").lower()
            if any(term in title for term in ("windows security", "enter credentials", "unlock database", "master password")):
                return True, f"Target window title '{title}' indicates a credential prompt."
            if "credential dialog" in class_name:
                return True, f"Target window class '{class_name}' is a credential dialog."
        except Exception:
            pass

        # 3. Direct Win32 control style checks on edit controls
        try:
            child = cls._find_edit_control(target_hwnd)
            if child and win32gui.IsWindow(child):
                style = win32gui.GetWindowLong(child, win32con.GWL_STYLE)
                if style & win32con.ES_PASSWORD:
                    return True, "Target control has Win32 ES_PASSWORD style."
                try:
                    pwd_char = win32gui.SendMessage(child, win32con.EM_GETPASSWORDCHAR, 0, 0)
                    if pwd_char != 0:
                        return True, "Target control has Win32 password mask character set."
                except Exception:
                    pass
        except Exception:
            pass

        # 4. Microsoft UI Automation CurrentIsPassword check on active focused element
        try:
            import comtypes.client
            mod = comtypes.client.GetModule("UIAutomationCore.dll")
            if not hasattr(cls, "_uia_instance") or cls._uia_instance is None:
                cls._uia_instance = comtypes.client.CreateObject(mod.CUIAutomation)
            focused = cls._uia_instance.GetFocusedElement()
            if focused and bool(getattr(focused, "CurrentIsPassword", 0)):
                return True, "Target control exposes UIA IsPassword property."
        except Exception:
            pass

        return False, ""

    @classmethod
    def inject_with_status(
        cls,
        text: str,
        target_hwnd: Optional[int] = None,
        preserve_clipboard: bool = True,
        verify_confirmation: bool = False,
        expected_token: Optional[str] = None
    ) -> InjectionResult:
        """
        Truthful text injection with authoritative result statuses:
        - CONFIRMED_INSERTED: Physical verification succeeded in target buffer.
        - SENT_UNVERIFIED: Keystrokes dispatched to verified focus; target is opaque/unreadable.
        - FAILED_RECOVERY_AVAILABLE: Target window focus changed or invalid; saved to recovery.
        - ERROR: Exception or technical failure.
        """
        if not text:
            return InjectionResult(status=InjectionStatus.ERROR, error_message="Empty text provided.")

        # 1. Target window existence and focus security check
        if HAS_WIN32 and sys.platform == "win32":
            if target_hwnd:
                if not win32gui.IsWindow(target_hwnd):
                    cls.last_injected_text = text
                    return InjectionResult(
                        status=InjectionStatus.FAILED_RECOVERY_AVAILABLE,
                        error_message=f"Target HWND {target_hwnd} is no longer valid. Preserved in recovery buffer.",
                        recovery_available=True
                    )

                # Check if active foreground is target or shares hierarchy with target
                cur_fg = win32gui.GetForegroundWindow()
                if cur_fg != target_hwnd and not cls._is_same_window_hierarchy(target_hwnd, cur_fg):
                    cls._safe_set_foreground(target_hwnd)
                    time.sleep(0.04)

            # Validate that a known, genuine foreground window exists before any clipboard work
            ok, cur_fg, err_msg = cls._resolve_verified_foreground(target_hwnd)
            if not ok:
                cls.last_injected_text = text
                print(f"[Injector Security] {err_msg} Paste aborted; saved to recovery buffer.")
                return InjectionResult(
                    status=InjectionStatus.FAILED_RECOVERY_AVAILABLE,
                    target_hwnd=target_hwnd,
                    error_message=err_msg,
                    recovery_available=True
                )

            integrity = target_has_higher_integrity(target_hwnd or cur_fg)
            if integrity is not False:
                cls.last_injected_text = text
                reason = (
                    "Target is running as Administrator. Use Copy Last and paste manually."
                    if integrity else "Target permissions could not be verified. Use Copy Last and paste manually."
                )
                return InjectionResult(
                    status=InjectionStatus.FAILED_RECOVERY_AVAILABLE,
                    target_hwnd=target_hwnd or cur_fg,
                    error_message=reason,
                    recovery_available=True,
                )

            # Credential and password field protection: never inject passwords or retain in recovery
            is_pwd, pwd_reason = cls._is_password_target(target_hwnd or cur_fg)
            if is_pwd:
                print(f"[Injector Security] Password target detected ({pwd_reason}). Text injection aborted to prevent credential leakage.")
                return InjectionResult(
                    status=InjectionStatus.FAILED_RECOVERY_AVAILABLE,
                    target_hwnd=target_hwnd or cur_fg,
                    error_message=f"Target is a password or credential field ({pwd_reason}). Dictation is blocked for security.",
                    recovery_available=False,
                )

        # A token that was already in the document is not proof this paste
        # arrived. Record the target buffer before dispatch for comparison.
        before_buffer = (
            cls.read_window_buffer(target_hwnd)
            if verify_confirmation and target_hwnd else None
        )

        # Command Prompt hosted by conhost or Windows Terminal may ignore
        # Shift+Insert even though the key events were accepted. Send Unicode
        # text directly for these verified terminal window classes.
        direct_terminal = False
        if HAS_WIN32 and sys.platform == "win32" and target_hwnd:
            try:
                direct_terminal = win32gui.GetClassName(target_hwnd).lower() in {
                    "consolewindowclass", "cascadia_hosting_window_class",
                }
            except Exception:
                pass
        if direct_terminal:
            cls.last_injected_text = text
            cls.last_target_hwnd = target_hwnd
            try:
                cls.last_target_title = win32gui.GetWindowText(target_hwnd)
            except Exception:
                pass
            if "\n" in text or "\r" in text:
                return InjectionResult(
                    status=InjectionStatus.FAILED_RECOVERY_AVAILABLE,
                    target_hwnd=target_hwnd,
                    error_message="Terminal text contains a newline. Copy Last and paste it manually.",
                    recovery_available=True,
                )
            classic_console = False
            try:
                classic_console = win32gui.GetClassName(target_hwnd).lower() == "consolewindowclass"
            except Exception:
                pass
            if cls.inject_unicode_sendinput(text, target_hwnd, use_virtual_keys=classic_console):
                return InjectionResult(
                    status=InjectionStatus.SENT_UNVERIFIED,
                    chars_sent=len(text), target_hwnd=target_hwnd,
                )
            return InjectionResult(
                status=InjectionStatus.SENT_UNVERIFIED,
                target_hwnd=target_hwnd,
                error_message="Terminal typing could not be confirmed. Check the target before retrying.",
                recovery_available=True,
            )

        # 2. Capture the clipboard before staging the dictation. A restore still pending
        # from the previous paste holds the user's content, so keep that snapshot while
        # the clipboard still holds the previous dictation.
        snapshot: Optional[ClipboardSnapshot] = None
        old_lease: Optional[Any] = None
        with cls._restore_lock:
            cls._restore_generation += 1
            paste_gen = cls._restore_generation
            cls._paste_in_flight_gen = paste_gen
            cls._consumed_in_gen = None
            restore_pending = cls._restore_timer is not None
            if cls._restore_timer is not None:
                cls._restore_timer.cancel()
                cls._restore_timer = None
            if preserve_clipboard:
                if restore_pending and cls._original_clipboard is not None and cls._clipboard_still_ours():
                    snapshot = cls._original_clipboard
                else:
                    snapshot = cls._capture_clipboard()
            cls._original_clipboard = snapshot if snapshot is not None and snapshot.faithful else None
            old_lease, cls._active_clipboard_lease = cls._active_clipboard_lease, None
            if old_lease is not None:
                old_lease.suppress_receipts()

        if old_lease is not None:
            try:
                old_lease.close(for_restore=True)
            except Exception:
                pass

        cls.last_injected_text = text
        try:
            from engine.writing_intelligence import get_correction_detector
            get_correction_detector().record_injection(text, hwnd=target_hwnd)
        except Exception:
            pass

        # Safely track intended target editor for recovery and "Paste Last"
        intended_editor = target_hwnd or (cur_fg if ('cur_fg' in locals() and cur_fg) else None)
        if intended_editor and not cls._is_flowpilot_window(intended_editor):
            cls.last_target_hwnd = intended_editor
            if HAS_WIN32 and sys.platform == "win32":
                try:
                    cls.last_target_title = win32gui.GetWindowText(intended_editor)
                except Exception:
                    pass

        # Determine target application performance profile before try block (Wispr slow-app guidance)
        cur_fg_proc = cur_fg if (HAS_WIN32 and sys.platform == "win32" and 'cur_fg' in locals()) else None
        target_proc = cls._get_target_process_name(target_hwnd or cur_fg_proc)
        is_remote = target_proc in cls.REMOTE_APP_PROCESSES
        is_slow = (target_proc in cls.SLOW_APP_PROCESSES) or is_remote
        key_dwell_sec = 0.050 if is_remote else (0.040 if is_slow else 0.02)
        post_paste_delay = 0.15 if is_remote else (0.10 if is_slow else 0.06)
        clipboard_hold_sec = 5.0 if is_remote else (3.5 if is_slow else 1.8)
        clipboard_quiet_sec = 0.75 if is_remote else (0.45 if is_slow else 0.25)

        if snapshot is not None and not snapshot.faithful:
            logger.info("Clipboard left untouched (%s); delivering without the clipboard.", snapshot.reason)
            with cls._restore_lock:
                if cls._paste_in_flight_gen == paste_gen:
                    cls._paste_in_flight_gen = None
            return cls._deliver_without_clipboard(text, target_hwnd, verify_confirmation,
                                                  expected_token, before_buffer)

        keys_dispatch_started = False
        try:
            # 3. Stage text on clipboard with delayed-render read receipt when supported,
            # falling back seamlessly to immediate clipboard write with lock retry.
            cls._last_copy_seq = None
            cls._last_write_seq = None
            staged_with_lease = False
            if (
                preserve_clipboard
                and cls._original_clipboard is not None
                and cls._uses_native_clipboard()
                and cls._safe_clipboard_copy_is_default()
            ):
                lease = clipboard_snapshot.stage_text_with_receipt(
                    text,
                    exclude_from_history=True,
                    on_consumed=lambda seq, g=paste_gen, t=text, q=clipboard_quiet_sec: cls._on_clipboard_consumed(g, seq, t, q),
                    on_ownership_lost=lambda g=paste_gen: cls._on_clipboard_ownership_lost(g),
                )
                if lease is not None:
                    with cls._restore_lock:
                        if cls._restore_generation == paste_gen:
                            cls._active_clipboard_lease = lease
                            staged_with_lease = True
                    if staged_with_lease:
                        cls._last_write_seq = lease.sequence
                        cls._last_copy_seq = lease.sequence
                    else:
                        lease.suppress_receipts()
                        lease.close(for_restore=True)

            if not staged_with_lease:
                if not cls._safe_clipboard_copy(text):
                    # Attempt direct Win32 EM_REPLACESEL on child edit control (e.g. RichEditD2DPT / Edit)
                    edit_ctrl = cls._find_edit_control(target_hwnd) if target_hwnd else None
                    if edit_ctrl and edit_ctrl != target_hwnd:
                        try:
                            import ctypes
                            keys_dispatch_started = True
                            ctypes.windll.user32.SendMessageW(edit_ctrl, 0x00C2, 1, text)
                            cls.last_injected_text = text
                            if verify_confirmation and target_hwnd:
                                check_val = expected_token if expected_token is not None else text.strip()
                                if cls._verify_new_text_injected(check_val, target_hwnd, before_buffer, timeout=0.6):
                                    return InjectionResult(
                                        status=InjectionStatus.CONFIRMED_INSERTED,
                                        chars_sent=len(text),
                                        target_hwnd=target_hwnd
                                    )
                            return InjectionResult(status=InjectionStatus.SENT_UNVERIFIED, chars_sent=len(text), target_hwnd=target_hwnd)
                        except Exception as exc:
                            if keys_dispatch_started:
                                logger.warning("Direct edit dispatch could not be confirmed: %s", exc)
                                return InjectionResult(
                                    status=InjectionStatus.SENT_UNVERIFIED,
                                    chars_sent=len(text), target_hwnd=target_hwnd,
                                )

                    print("[Injector Warning] Clipboard copy failed. Falling back to direct SendInput Unicode typing...")
                    typed_ok = cls.inject_unicode_sendinput(text, target_hwnd)
                    if typed_ok:
                        return InjectionResult(status=InjectionStatus.SENT_UNVERIFIED, chars_sent=len(text), target_hwnd=target_hwnd)
                    return InjectionResult(status=InjectionStatus.ERROR, error_message="Direct injection and clipboard copy failed.")
                # The native write reports its own sequence number; other platforms read it now.
                cls._last_copy_seq = (cls._last_write_seq if cls._last_write_seq is not None
                                      else cls._get_clipboard_sequence_number())
            time.sleep(0.015)

            # 4. Detect console/terminal requiring Shift+Insert instead of Ctrl+V
            is_terminal = False
            if HAS_WIN32 and sys.platform == "win32":
                if target_proc in cls.TERMINAL_APP_PROCESSES:
                    is_terminal = True
                if not is_terminal and target_hwnd:
                    try:
                        cls_name = win32gui.GetClassName(target_hwnd)
                        if cls_name and any(x in cls_name.lower() for x in ("consolewindowclass", "cascadia", "terminal", "mintty", "virtualconsoleclass")):
                            is_terminal = True
                    except Exception:
                        pass

                # Clipboard setup can yield long enough for another window to
                # take focus. Never send Ctrl+V to that unrelated application or during activation changes.
                ok, cur_fg_now, err_msg = cls._resolve_verified_foreground(target_hwnd)
                if not ok:
                    cls.last_injected_text = text
                    # Put the user's clipboard back now so the newly focused app is not
                    # handed the dictation; a newer user copy is never overwritten.
                    if preserve_clipboard:
                        with cls._restore_lock:
                            saved, cls._original_clipboard = cls._original_clipboard, None
                            lease, cls._active_clipboard_lease = cls._active_clipboard_lease, None
                            if lease is not None:
                                lease.suppress_receipts()
                            seq_to_check = lease.sequence if lease is not None else cls._last_copy_seq
                        if saved is not None:
                            cls._restore_clipboard(saved, text, seq_to_check)
                        if lease is not None:
                            try:
                                lease.close(for_restore=True)
                            except Exception:
                                pass
                    print(f"[Injector Security] {err_msg} Paste aborted; saved to recovery buffer.")
                    return InjectionResult(
                        status=InjectionStatus.FAILED_RECOVERY_AVAILABLE,
                        target_hwnd=target_hwnd,
                        error_message=err_msg,
                        recovery_available=True,
                    )

            # 5. Keystroke dispatch (Ctrl+V / Shift+Insert)
            if HAS_WIN32 and sys.platform == "win32":
                # Ensure physical modifiers from the user's hotkey are released before dispatching paste
                cls._wait_for_physical_modifiers_release(timeout_sec=0.20)
                keys_dispatch_started = True
                extra = cls.FLOWPILOT_SYNTHETIC_EXTRA_INFO
                if is_terminal:
                    shift_scan = 0
                    ins_scan = 0
                    try:
                        shift_scan = win32api.MapVirtualKey(win32con.VK_SHIFT, 0)
                        ins_scan = win32api.MapVirtualKey(win32con.VK_INSERT, 0)
                    except Exception:
                        pass
                    # Insert is an extended (navigation) key. Without the flag Windows
                    # reads it as numpad Insert and, with Num Lock on, synthesizes a
                    # Shift release, so terminals receive a bare Insert (ESC[2~).
                    ext = win32con.KEYEVENTF_EXTENDEDKEY
                    win32api.keybd_event(win32con.VK_SHIFT, shift_scan, 0, extra)
                    win32api.keybd_event(win32con.VK_INSERT, ins_scan, ext, extra)
                    time.sleep(key_dwell_sec)
                    win32api.keybd_event(win32con.VK_INSERT, ins_scan, ext | win32con.KEYEVENTF_KEYUP, extra)
                    win32api.keybd_event(win32con.VK_SHIFT, shift_scan, win32con.KEYEVENTF_KEYUP, extra)
                else:
                    v_scan = 0
                    ctrl_scan = 0
                    try:
                        v_scan = win32api.MapVirtualKey(ord('V'), 0)
                        ctrl_scan = win32api.MapVirtualKey(win32con.VK_CONTROL, 0)
                    except Exception:
                        pass
                    win32api.keybd_event(win32con.VK_CONTROL, ctrl_scan, 0, extra)
                    win32api.keybd_event(ord('V'), v_scan, 0, extra)
                    time.sleep(key_dwell_sec)
                    win32api.keybd_event(ord('V'), v_scan, win32con.KEYEVENTF_KEYUP, extra)
                    win32api.keybd_event(win32con.VK_CONTROL, ctrl_scan, win32con.KEYEVENTF_KEYUP, extra)
                time.sleep(post_paste_delay)
            elif sys.platform == "darwin":
                # macOS Cmd+V
                try:
                    from pynput.keyboard import Controller, Key
                    kb = Controller()
                    kb.press(Key.cmd)
                    kb.press('v')
                    time.sleep(0.015)
                    kb.release('v')
                    kb.release(Key.cmd)
                except Exception:
                    try:
                        import subprocess
                        subprocess.run(["osascript", "-e", 'tell application "System Events" to keystroke "v" using command down'], check=False, timeout=0.2)
                    except Exception:
                        pass
            else:
                # Linux (X11 / Wayland) Ctrl+V
                try:
                    from pynput.keyboard import Controller, Key
                    kb = Controller()
                    kb.press(Key.ctrl)
                    kb.press('v')
                    time.sleep(0.015)
                    kb.release('v')
                    kb.release(Key.ctrl)
                except Exception:
                    try:
                        import subprocess
                        subprocess.run(["xdotool", "key", "--clearmodifiers", "ctrl+v"], check=False, timeout=0.2)
                    except Exception:
                        pass

            print(f"[Injector] Successfully dispatched {len(text)} characters to HWND {target_hwnd}.")

            # 6. Physical confirmation verification if requested
            effective_target = target_hwnd or (cur_fg if ('cur_fg' in locals() and cur_fg) else None)
            if verify_confirmation and effective_target:
                check_val = expected_token if expected_token is not None else text.strip()
                if cls._verify_new_text_injected(check_val, effective_target, before_buffer, timeout=0.6):
                    return InjectionResult(
                        status=InjectionStatus.CONFIRMED_INSERTED,
                        chars_sent=len(text),
                        target_hwnd=effective_target
                    )

            # Standard opaque targets where buffer is not directly readable
            return InjectionResult(
                status=InjectionStatus.SENT_UNVERIFIED,
                chars_sent=len(text),
                target_hwnd=effective_target or target_hwnd
            )

        except Exception as e:
            if keys_dispatch_started:
                logger.warning("Paste dispatch may have reached target; refusing automatic retry: %s", e)
                return InjectionResult(
                    status=InjectionStatus.SENT_UNVERIFIED,
                    chars_sent=len(text), target_hwnd=target_hwnd,
                    error_message="Paste was sent but could not be confirmed. Check the target before retrying.",
                )
            print(f"[Injector Warning] Standard clipboard paste failed ({e}). Attempting direct SendInput Unicode fallback...")
            typed_ok = cls.inject_unicode_sendinput(text, target_hwnd)
            if typed_ok:
                return InjectionResult(status=InjectionStatus.SENT_UNVERIFIED, chars_sent=len(text), target_hwnd=target_hwnd)
            return InjectionResult(status=InjectionStatus.ERROR, error_message=str(e))

        finally:
            # 7. Put the user's clipboard back once the target has read the paste. The
            # restore re-checks, with the clipboard open, that it still holds this
            # dictation, so a newer user copy is never overwritten.
            lease_to_close: Optional[Any] = None
            with cls._restore_lock:
                if cls._paste_in_flight_gen == paste_gen:
                    cls._paste_in_flight_gen = None
                if preserve_clipboard and cls._original_clipboard is not None and cls._restore_generation == paste_gen:
                    if cls._last_copy_seq is None:
                        cls._original_clipboard = None  # the dictation was never staged
                        lease_to_close, cls._active_clipboard_lease = cls._active_clipboard_lease, None
                    else:
                        delay = (
                            clipboard_quiet_sec
                            if cls._consumed_in_gen == paste_gen
                            else clipboard_hold_sec
                        )
                        cls._schedule_clipboard_restore_locked(text, cls._last_copy_seq, delay)
            if lease_to_close is not None:
                try:
                    lease_to_close.suppress_receipts()
                    lease_to_close.close(for_restore=True)
                except Exception:
                    pass

    @classmethod
    def _schedule_clipboard_restore_locked(cls, text: str, expected_seq: int, delay_sec: float) -> None:
        timer: Optional[threading.Timer] = None

        def restore_worker():
            with cls._restore_lock:
                if cls._restore_timer is not timer:
                    return  # superseded by a newer paste, which now owns the snapshot
                cls._restore_timer = None
                saved, cls._original_clipboard = cls._original_clipboard, None
                lease, cls._active_clipboard_lease = cls._active_clipboard_lease, None
                if lease is not None:
                    lease.suppress_receipts()
                seq_to_check = lease.sequence if lease is not None else expected_seq
            if saved is None:
                if lease is not None:
                    try:
                        lease.close(for_restore=True)
                    except Exception:
                        pass
                return
            try:
                cls._restore_clipboard(saved, text, seq_to_check)
            except Exception as exc:
                print(f"[Injector Notice] Clipboard restore skipped: {exc}")
            finally:
                if lease is not None:
                    try:
                        lease.close(for_restore=True)
                    except Exception:
                        pass

        timer = threading.Timer(delay_sec, restore_worker)
        timer.daemon = True
        cls._restore_timer = timer
        timer.start()

    @classmethod
    def _schedule_clipboard_restore(cls, text: str, expected_seq: int, delay_sec: float) -> None:
        with cls._restore_lock:
            cls._schedule_clipboard_restore_locked(text, expected_seq, delay_sec)

    @classmethod
    def inject_last(cls, target_hwnd: Optional[int] = None) -> InjectionResult:
        """
        Re-injects the last dictated/formatted text into the intended target editor safely.
        If invoked from FlowPilot's dashboard, tray, or background hotkey,
        it automatically brings the intended external editor to the foreground.
        Never fires blind Ctrl+V into FlowPilot or unknown windows.
        """
        if not cls.last_injected_text:
            return InjectionResult(
                status=InjectionStatus.ERROR,
                error_message="No previous dictation text found in recovery buffer.",
                recovery_available=False
            )

        cur_fg = win32gui.GetForegroundWindow() if (HAS_WIN32 and sys.platform == "win32") else 0

        # Resolve intended target window
        chosen_target: Optional[int] = None
        if target_hwnd is not None and not cls._is_flowpilot_window(target_hwnd):
            chosen_target = target_hwnd
        elif cur_fg and not cls._is_flowpilot_window(cur_fg):
            chosen_target = cur_fg
        elif cls.last_target_hwnd and not cls._is_flowpilot_window(cls.last_target_hwnd):
            chosen_target = cls.last_target_hwnd

        if not chosen_target:
            # Safety invariant: Do not dispatch keystrokes to an unknown or FlowPilot window.
            # Safely place the text onto clipboard for user manual paste.
            copied = cls._safe_clipboard_copy(cls.last_injected_text)
            return InjectionResult(
                status=InjectionStatus.FAILED_RECOVERY_AVAILABLE,
                error_message=(
                    "Intended editor window is not open. Last dictation copied to clipboard for safe manual paste (Ctrl+V)."
                    if copied else
                    "Intended editor window is not open. Last dictation remains in memory; use Copy Last to retry."
                ),
                recovery_available=True
            )

        # Bring the intended editor to front if it isn't currently active
        if HAS_WIN32 and sys.platform == "win32":
            if cur_fg != chosen_target:
                cls._safe_set_foreground(chosen_target)
                time.sleep(0.08)

        return cls.inject_with_status(cls.last_injected_text, target_hwnd=chosen_target)

    @classmethod
    def inject(cls, text: str, target_hwnd: Optional[int] = None, preserve_clipboard: bool = True) -> bool:
        """Backward-compatible inject call returning True on sent/confirmed, False on failure."""
        res = cls.inject_with_status(text, target_hwnd, preserve_clipboard=preserve_clipboard)
        return bool(res)

    @classmethod
    def inject_terminal_dual_mode(
        cls,
        text: str,
        target_hwnd: Optional[int] = None,
        prefer_direct_typing: bool = False,
        preserve_clipboard: bool = True
    ) -> InjectionResult:
        """
        Dual-mode terminal injector:
        Mode 1: Direct SendInput Unicode keystrokes (ideal for short commands, raw shells, or when clipboard is locked).
        Mode 2: Shift+Insert terminal-safe paste with verified clipboard state preservation.
        """
        if prefer_direct_typing:
            typed = cls.inject_unicode_sendinput(text, target_hwnd)
            if typed:
                return InjectionResult(
                    status=InjectionStatus.SENT_UNVERIFIED,
                    chars_sent=len(text),
                    target_hwnd=target_hwnd,
                )
        return cls.inject_with_status(text, target_hwnd, preserve_clipboard=preserve_clipboard)

    @classmethod
    def inject_unicode_sendinput(cls, text: str, target_hwnd: Optional[int] = None, use_virtual_keys: bool = False) -> bool:
        """
        Direct-typing fallback via Windows SendInput with KEYEVENTF_UNICODE.
        Bypasses the system clipboard entirely and types characters directly into the target control.
        Guarded: verifies target foreground focus before dispatching any keystrokes.
        """
        if not HAS_WIN32 or sys.platform != "win32":
            return False

        # Enter submits commands in terminals. A multiline transcript must never
        # execute a command as a side effect of the clipboard fallback.
        target_proc = cls._get_target_process_name(target_hwnd)
        if target_proc in cls.TERMINAL_APP_PROCESSES and ("\n" in text or "\r" in text):
            cls.last_injected_text = text
            return False

        if target_hwnd and win32gui.IsWindow(target_hwnd):
            cls._safe_set_foreground(target_hwnd)
            time.sleep(0.06)

        # Guarded foreground verification before any physical SendInput dispatch
        ok, cur_fg, err_msg = cls._resolve_verified_foreground(target_hwnd)
        if not ok:
            cls.last_injected_text = text
            print(f"[Injector Security] {err_msg} SendInput fallback aborted; target unverified.")
            return False

        if target_has_higher_integrity(target_hwnd or cur_fg) is not False:
            cls.last_injected_text = text
            print("[Injector Security] Target integrity is higher or unknown. SendInput aborted.")
            return False

        is_pwd, pwd_reason = cls._is_password_target(target_hwnd or cur_fg)
        if is_pwd:
            print(f"[Injector Security] Password target detected ({pwd_reason}). SendInput aborted.")
            return False

        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32

            class KEYBDINPUT(ctypes.Structure):
                _fields_ = [
                    ('wVk', wintypes.WORD),
                    ('wScan', wintypes.WORD),
                    ('dwFlags', wintypes.DWORD),
                    ('time', wintypes.DWORD),
                    ('dwExtraInfo', ctypes.c_size_t)
                ]

            class MOUSEINPUT(ctypes.Structure):
                _fields_ = [
                    ('dx', wintypes.LONG), ('dy', wintypes.LONG),
                    ('mouseData', wintypes.DWORD), ('dwFlags', wintypes.DWORD),
                    ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t),
                ]

            class HARDWAREINPUT(ctypes.Structure):
                _fields_ = [
                    ('uMsg', wintypes.DWORD), ('wParamL', wintypes.WORD),
                    ('wParamH', wintypes.WORD),
                ]

            class INPUT(ctypes.Structure):
                class _INPUT(ctypes.Union):
                    _fields_ = [('mi', MOUSEINPUT), ('ki', KEYBDINPUT), ('hi', HARDWAREINPUT)]
                _anonymous_ = ('_input',)
                _fields_ = [('type', wintypes.DWORD), ('_input', _INPUT)]

            if use_virtual_keys and not cls._wait_for_physical_modifiers_release(timeout_sec=0.25):
                # A held Ctrl/Alt would turn typed letters into shortcuts (Ctrl+C
                # interrupts a shell). Unicode input is unaffected by modifiers.
                use_virtual_keys = False
            plan = build_typing_events(text, use_virtual_keys=use_virtual_keys)
            inputs = []
            for vk, scan, flags in plan:
                inp = INPUT(type=1)
                inp.ki.wVk = vk
                inp.ki.wScan = scan if flags & KEYEVENTF_UNICODE_FLAG else (user32.MapVirtualKeyW(vk, 0) if vk else 0)
                inp.ki.dwFlags = flags
                inp.ki.dwExtraInfo = cls.FLOWPILOT_SYNTHETIC_EXTRA_INFO
                inputs.append(inp)

            if not inputs:
                return True

            arr = (INPUT * len(inputs))(*inputs)
            # Preparing a long Unicode sequence can outlast a focus change.
            ok, cur_fg, err_msg = cls._resolve_verified_foreground(target_hwnd)
            if not ok:
                cls.last_injected_text = text
                print(f"[Injector Security] {err_msg} SendInput dispatch aborted; target unverified.")
                return False
            sent = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
            cls.last_injected_text = text
            mode = "virtual-key" if use_virtual_keys else "Unicode"
            print(f"[Injector] Successfully typed {len(text)} characters ({mode} input) directly to target window.")
            return sent == len(inputs)
        except Exception as e:
            print(f"[Injector Error] SendInput Unicode typing failed: {e}")
            return False

    @classmethod
    def _read_via_ui_automation(cls, target_hwnd: int) -> Optional[str]:
        """
        Reads document text via Microsoft UI Automation from target_hwnd.
        Handles IUIAutomationTextPattern and IUIAutomationValuePattern across
        WinUI 3 Notepad, Chromium, Electron, Microsoft Word, and Qt surfaces.
        """
        if not HAS_WIN32 or not target_hwnd or sys.platform != "win32":
            return None

        # Terminal consoles (Windows Terminal, conhost, mintty) fault on UIA TextPattern
        target_proc = cls._get_target_process_name(target_hwnd)
        if target_proc in cls.TERMINAL_APP_PROCESSES:
            return None
        try:
            cname = win32gui.GetClassName(target_hwnd).lower()
            if any(x in cname for x in ("consolewindowclass", "cascadia", "terminal", "mintty", "virtualconsoleclass")):
                return None
        except Exception:
            pass
        try:
            import pythoncom
            pythoncom.CoInitialize()
            import comtypes.client
            mod = comtypes.client.GetModule("UIAutomationCore.dll")
            if not hasattr(cls, "_uia_instance") or cls._uia_instance is None:
                cls._uia_instance = comtypes.client.CreateObject(mod.CUIAutomation)
            uia = cls._uia_instance
            elem = uia.ElementFromHandle(target_hwnd)
            if not elem:
                return None

            # 1. Focused element fast-path: query active focused control first (O(1) optimization)
            try:
                focused = uia.GetFocusedElement()
                if focused:
                    f_hwnd = getattr(focused, "CurrentNativeWindowHandle", 0)
                    is_match = (f_hwnd == target_hwnd)
                    if not is_match and f_hwnd and win32gui.IsWindow(f_hwnd):
                        try:
                            if win32gui.GetAncestor(f_hwnd, win32con.GA_ROOT) == target_hwnd:
                                is_match = True
                        except Exception:
                            pass
                    if is_match:
                        try:
                            tp = focused.GetCurrentPattern(mod.UIA_TextPatternId)
                            if tp:
                                t_obj = tp.QueryInterface(mod.IUIAutomationTextPattern)
                                txt = t_obj.DocumentRange.GetText(100000)
                                if txt and txt.strip():
                                    return txt
                        except Exception:
                            pass
                        try:
                            vp = focused.GetCurrentPattern(mod.UIA_ValuePatternId)
                            if vp:
                                v_obj = vp.QueryInterface(mod.IUIAutomationValuePattern)
                                val = v_obj.CurrentValue
                                if val and val.strip() and val.strip() != "python":
                                    return val
                        except Exception:
                            pass
            except Exception:
                pass

            walker = uia.RawViewWalker

            # Breadth-first search of UI elements for document text or edit value
            queue = [elem]
            visited = 0
            while queue and visited < 30:
                current = queue.pop(0)
                visited += 1

                # Query TextPattern for document surfaces
                try:
                    tp = current.GetCurrentPattern(mod.UIA_TextPatternId)
                    if tp:
                        t_obj = tp.QueryInterface(mod.IUIAutomationTextPattern)
                        txt = t_obj.DocumentRange.GetText(100000)
                        if txt and txt.strip():
                            return txt
                except Exception:
                    pass

                # Query ValuePattern for input fields (excluding top-level window titles)
                if current != elem:
                    try:
                        vp = current.GetCurrentPattern(mod.UIA_ValuePatternId)
                        if vp:
                            v_obj = vp.QueryInterface(mod.IUIAutomationValuePattern)
                            val = v_obj.CurrentValue
                            if val and val.strip() and val.strip() != "python":
                                return val
                    except Exception:
                        pass

                # Enqueue children for traversal
                try:
                    child = walker.GetFirstChildElement(current)
                    while child:
                        queue.append(child)
                        child = walker.GetNextSiblingElement(child)
                except Exception:
                    pass

            return None
        except Exception:
            return None

    @classmethod
    def read_window_buffer(cls, target_hwnd: int) -> Optional[str]:
        """
        Read a Win32 or modern document buffer without changing focus or clipboard.
        First tries Win32 WM_GETTEXT on leaf edit controls if available.
        Falls back to Microsoft UI Automation for modern WinUI 3 Notepad,
        Chromium, Electron, Office, and Qt editor surfaces.

        Opaque controls return None, never a clipboard value masquerading as
        physical proof that the text arrived in the intended field.
        """
        if not HAS_WIN32 or not target_hwnd or sys.platform != "win32":
            return None
        if not win32gui.IsWindow(target_hwnd):
            return None

        # 1. Win32 WM_GETTEXT on child edit control (Notepad legacy, Edit, RichEdit)
        edit_ctrl = cls._find_edit_control(target_hwnd)
        if edit_ctrl and edit_ctrl != target_hwnd and win32gui.IsWindow(edit_ctrl):
            try:
                import ctypes
                user32 = ctypes.windll.user32
                send_timeout = user32.SendMessageTimeoutW
                send_timeout.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t,
                                         ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint,
                                         ctypes.POINTER(ctypes.c_size_t))
                send_timeout.restype = ctypes.c_void_p
                result = ctypes.c_size_t()
                if send_timeout(edit_ctrl, win32con.WM_GETTEXTLENGTH,
                                    0, None, 0x0002, 150, ctypes.byref(result)):
                    buf_len = min(result.value, 100000) + 1
                    buf = ctypes.create_unicode_buffer(buf_len)
                    if send_timeout(edit_ctrl, win32con.WM_GETTEXT,
                                        buf_len, ctypes.cast(buf, ctypes.c_void_p),
                                        0x0002, 150, ctypes.byref(result)):
                        if buf.value:
                            return buf.value
            except Exception:
                pass

        # 2. Modern UI Automation fallback (WinUI 3 Notepad, Chromium, Electron, Office, Qt)
        return cls._read_via_ui_automation(target_hwnd)

    @classmethod
    def get_caret_surrounding_text(
        cls,
        target_hwnd: int = None,
        char_limit: int = 250
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        Inspects the target editor window at target_hwnd to extract preceding and
        following text surrounding the active caret or selection range.
        Uses Win32 EM_GETSEL for Edit/RichEdit controls, and UIA TextPattern for modern apps.
        Returns (preceding_text, following_text). If unavailable, returns (None, None).
        """
        if not HAS_WIN32 or not target_hwnd or sys.platform != "win32":
            return None, None
        if not win32gui.IsWindow(target_hwnd):
            return None, None

        # Terminal consoles (Windows Terminal, conhost, mintty) fault on UIA TextPattern
        target_proc = cls._get_target_process_name(target_hwnd)
        if target_proc in cls.TERMINAL_APP_PROCESSES:
            return None, None
        try:
            cname = win32gui.GetClassName(target_hwnd).lower()
            if any(x in cname for x in ("consolewindowclass", "cascadia", "terminal", "mintty", "virtualconsoleclass")):
                return None, None
        except Exception:
            pass

        # 1. Win32 EM_GETSEL on Edit / RichEdit controls
        try:
            edit_ctrl = cls._find_edit_control(target_hwnd)
            if edit_ctrl and win32gui.IsWindow(edit_ctrl):
                import ctypes
                user32 = ctypes.windll.user32
                start_val = ctypes.c_uint32()
                end_val = ctypes.c_uint32()
                res = ctypes.c_size_t()
                # EM_GETSEL = 0x00B0
                if user32.SendMessageTimeoutW(
                    ctypes.c_void_p(edit_ctrl),
                    0x00B0,
                    ctypes.byref(start_val),
                    ctypes.byref(end_val),
                    0x0002,
                    150,
                    ctypes.byref(res)
                ):
                    full_buf = cls.read_window_buffer(target_hwnd)
                    if full_buf is not None:
                        c_start = start_val.value
                        c_end = end_val.value
                        if 0 <= c_start <= len(full_buf):
                            prec = full_buf[max(0, c_start - char_limit):c_start]
                            foll = full_buf[c_end:min(len(full_buf), c_end + char_limit)]
                            return (prec if prec else None, foll if foll else None)
        except Exception:
            pass

        # 2. Modern UI Automation TextPattern selection inspection
        try:
            import pythoncom
            pythoncom.CoInitialize()
            import comtypes.client
            mod = comtypes.client.GetModule("UIAutomationCore.dll")
            if not hasattr(cls, "_uia_instance") or cls._uia_instance is None:
                cls._uia_instance = comtypes.client.CreateObject(mod.CUIAutomation)
            uia = cls._uia_instance
            focused = uia.GetFocusedElement()
            if focused:
                f_hwnd = getattr(focused, "CurrentNativeWindowHandle", 0)
                is_match = (f_hwnd == target_hwnd)
                if not is_match and f_hwnd and win32gui.IsWindow(f_hwnd):
                    try:
                        if win32gui.GetAncestor(f_hwnd, win32con.GA_ROOT) == target_hwnd:
                            is_match = True
                    except Exception:
                        pass
                if is_match:
                    try:
                        tp = focused.GetCurrentPattern(mod.UIA_TextPatternId)
                        if tp:
                            t_obj = tp.QueryInterface(mod.IUIAutomationTextPattern)
                            sel_arr = t_obj.GetSelection()
                            if sel_arr and sel_arr.Length > 0:
                                sel_range = sel_arr.GetElement(0)
                                doc_range = t_obj.DocumentRange

                                pre_range = doc_range.Clone()
                                pre_range.MoveEndpointByRange(1, sel_range, 0)
                                prec = pre_range.GetText(char_limit)

                                post_range = doc_range.Clone()
                                post_range.MoveEndpointByRange(0, sel_range, 1)
                                foll = post_range.GetText(char_limit)
                                return (prec if prec else None, foll if foll else None)
                    except Exception:
                        pass
        except Exception:
            pass

        return None, None


    @classmethod
    def verify_text_injected(cls, expected_text: str, target_hwnd: int, timeout: float = 2.5) -> bool:
        """
        Check physical presence in a document buffer. This does not prove that
        a new paste occurred when the text was already present beforehand.
        """
        start = time.time()
        clean_expected = expected_text.strip().lower()
        if not clean_expected:
            return True
        prefix = clean_expected[:40].strip()
        while time.time() - start < timeout:
            buf = cls.read_window_buffer(target_hwnd)
            if buf:
                buf_lower = buf.lower()
                if clean_expected in buf_lower or (prefix and prefix in buf_lower):
                    return True
            time.sleep(0.06)
        return False

    @classmethod
    def _verify_new_text_injected(
        cls, expected_text: str, target_hwnd: int,
        before_buffer: Optional[str], timeout: float = 0.6
    ) -> bool:
        """Confirm delivery only when the expected text appears more often than before."""
        expected = expected_text.strip().casefold()
        if before_buffer is None or not expected:
            return False
        before_count = before_buffer.casefold().count(expected)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            after_buffer = cls.read_window_buffer(target_hwnd)
            if after_buffer is not None and after_buffer.casefold().count(expected) > before_count:
                return True
            time.sleep(0.06)
        return False

