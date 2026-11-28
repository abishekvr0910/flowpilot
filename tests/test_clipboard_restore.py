"""Clipboard capture and restore around automatic paste (v3.2.3 close-out).

In-memory tests drive the real capture and restore code through a fake clipboard
and invoke the actual scheduled restore callback, including a newer user copy and
focus loss. The Windows tests repeat the key cases on the real clipboard with plain
text, HTML and RTF, an image, a newer copy and embedded-object content. Keystrokes
and focus checks are mocked; nothing is typed into another application.
"""

import os
import struct
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

_PROFILE = tempfile.mkdtemp(prefix="fp_clip_restore_")
os.environ["FLOWPILOT_CONFIG_DIR"] = _PROFILE
os.environ["FLOWPILOT_CONFIG_FILE"] = str(Path(_PROFILE) / "config.json")
os.environ["FLOWPILOT_MUTEX_NAME"] = f"FlowPilot_ClipRestoreTest_{os.getpid()}"

from engine import clipboard_snapshot as cs  # noqa: E402
from engine.clipboard_snapshot import ClipboardSnapshot  # noqa: E402
from engine.text_injector import InjectionStatus, TextInjector  # noqa: E402
from tests.clipboard_fakes import (EMBED_SOURCE, HTML_FORMAT, OLE_PRIVATE, PNG_FORMAT,  # noqa: E402
                                   RTF_FORMAT, MemoryClipboard, installed, text_bytes)

HTML = (b"Version:0.9\r\nStartHTML:0000000105\r\nEndHTML:0000000185\r\nStartFragment:0000000141\r\n"
        b"EndFragment:0000000149\r\n<html><body><!--StartFragment--><b>FP</b><!--EndFragment--></body></html>\0")
RTF = b"{\\rtf1\\ansi FlowPilot {\\b clipboard} fixture}\0"


def tiny_dib():
    header = struct.pack("<IiiHHIIiiII", 40, 2, 2, 1, 24, 0, 16, 2835, 2835, 0, 0)
    return header + bytes([0, 0, 255, 0, 255, 0, 0, 0, 255, 0, 0, 255, 255, 255, 0, 0])


class TimerCapture:
    """Stands in for threading.Timer so a test can fire the real restore callback."""

    def __init__(self):
        self.timers = []

    def __call__(self, delay, fn, *args, **kwargs):
        timer = SimpleNamespace(delay=delay, fn=fn, started=False, cancelled=False, daemon=False)
        timer.start = lambda: setattr(timer, "started", True)
        timer.cancel = lambda: setattr(timer, "cancelled", True)
        self.timers.append(timer)
        return timer

    def fire(self, index=-1):
        self.timers[index].fn()


def reset_injector_state():
    TextInjector._restore_timer = None
    TextInjector._original_clipboard = None
    TextInjector._last_copy_seq = None
    TextInjector._last_write_seq = None
    TextInjector.last_injected_text = ""


def target_patches(stack, focus=None, typed=True, timers=None, resolve=None):
    """Mock the target window and keystrokes; return (keybd mock, unicode typing mock)."""
    focus_results = list(focus) if focus else None

    def resolve_from_list(_hwnd):
        if focus_results and len(focus_results) > 1:
            return focus_results.pop(0)
        return focus_results[0] if focus_results else (True, 100, None)

    resolve = resolve or resolve_from_list
    stack.enter_context(patch.object(TextInjector, "_uses_native_clipboard", return_value=True))
    stack.enter_context(patch.object(TextInjector, "_resolve_verified_foreground", side_effect=resolve))
    stack.enter_context(patch.object(TextInjector, "_is_password_target", return_value=(False, "")))
    stack.enter_context(patch.object(TextInjector, "_is_flowpilot_window", return_value=False))
    stack.enter_context(patch.object(TextInjector, "_get_target_process_name", return_value="notepad.exe"))
    stack.enter_context(patch.object(TextInjector, "_wait_for_physical_modifiers_release", return_value=True))
    stack.enter_context(patch("engine.text_injector.target_has_higher_integrity", return_value=False))
    stack.enter_context(patch("engine.text_injector.win32gui.IsWindow", return_value=True))
    stack.enter_context(patch("engine.text_injector.win32gui.GetForegroundWindow", return_value=100))
    stack.enter_context(patch("engine.text_injector.win32gui.GetClassName", return_value="Notepad"))
    stack.enter_context(patch("engine.text_injector.win32gui.GetWindowText", return_value="Untitled"))
    keybd = stack.enter_context(patch("engine.text_injector.win32api.keybd_event"))
    unicode_typing = stack.enter_context(patch.object(TextInjector, "inject_unicode_sendinput", return_value=typed))
    if timers is not None:
        stack.enter_context(patch("engine.text_injector.threading.Timer", side_effect=timers))
    return keybd, unicode_typing


def pressed_ctrl_v(keybd):
    return ord("V") in [c.args[0] for c in keybd.call_args_list]


class MemoryClipboardRestoreTests(unittest.TestCase):
    def setUp(self):
        reset_injector_state()

    def paste(self, board, text, timers, **kw):
        with ExitStack() as stack:
            stack.enter_context(installed(board))
            keybd, typing = target_patches(stack, timers=timers, **kw)
            result = TextInjector.inject_with_status(text, target_hwnd=100)
        return result, keybd, typing

    def fire(self, board, timers, index=-1):
        with installed(board):
            timers.fire(index)

    def test_plain_text_is_restored_by_the_scheduled_callback(self):
        board, timers = MemoryClipboard([(cs.CF_UNICODETEXT, text_bytes("user text"))]), TimerCapture()
        result, keybd, _ = self.paste(board, "dictated words", timers)
        self.assertEqual(result.status, InjectionStatus.SENT_UNVERIFIED)
        self.assertTrue(pressed_ctrl_v(keybd))
        self.assertEqual(board.text(), "dictated words", "the dictation is on the clipboard during the hold")
        self.assertEqual(len(timers.timers), 1)
        self.fire(board, timers)
        self.assertEqual(board.text(), "user text")

    def test_html_rtf_and_image_formats_are_restored_byte_for_byte(self):
        original = [(cs.CF_UNICODETEXT, text_bytes("FP")), (HTML_FORMAT, HTML), (RTF_FORMAT, RTF),
                    (cs.CF_DIB, tiny_dib()), (PNG_FORMAT, b"\x89PNG fixture"), (cs.CF_BITMAP, None),
                    (cs.CF_LOCALE, b"\x09\x04\x00\x00")]
        board, timers = MemoryClipboard(original), TimerCapture()
        self.paste(board, "dictated words", timers)
        self.fire(board, timers)
        expected = [(fmt, data) for fmt, data in original if fmt != cs.CF_BITMAP]
        self.assertEqual(board.contents(), expected,
                         "every readable format returns unchanged; Windows recreates CF_BITMAP from the DIB")

    def test_newer_copy_during_hold_is_not_overwritten(self):
        board, timers = MemoryClipboard([(cs.CF_UNICODETEXT, text_bytes("user text"))]), TimerCapture()
        self.paste(board, "dictated words", timers)
        board.other_app_copy("newer user copy")
        self.fire(board, timers)
        self.assertEqual(board.text(), "newer user copy")

    def test_copy_without_sequence_change_is_caught_by_the_text_check(self):
        board, timers = MemoryClipboard([(cs.CF_UNICODETEXT, text_bytes("user text"))]), TimerCapture()
        self.paste(board, "dictated words", timers)
        board.items = [(cs.CF_UNICODETEXT, text_bytes("copy in the same instant"))]
        self.fire(board, timers)
        self.assertEqual(board.text(), "copy in the same instant")

    def test_restore_checks_and_writes_inside_one_clipboard_ownership(self):
        board, timers = MemoryClipboard([(cs.CF_UNICODETEXT, text_bytes("user text"))]), TimerCapture()
        self.paste(board, "dictated words", timers)
        board.log.clear()
        self.fire(board, timers)
        self.assertEqual(board.log.count("open"), 1)
        self.assertEqual(board.log[0], "open")
        self.assertEqual(board.log[-1], "close")
        inside = board.log[1:-1]
        self.assertLess(inside.index("sequence"), inside.index("empty"))
        self.assertLess(inside.index(("read", cs.CF_UNICODETEXT)), inside.index("empty"))

    def test_focus_loss_restores_at_once_and_keeps_a_newer_copy(self):
        board = MemoryClipboard([(cs.CF_UNICODETEXT, text_bytes("user text")), (HTML_FORMAT, HTML)])
        before = board.contents()
        lost = [(True, 100, None), (False, 999, "Focus switched to 999")]
        result, keybd, _ = self.paste(board, "dictated words", TimerCapture(), focus=lost)
        self.assertEqual(result.status, InjectionStatus.FAILED_RECOVERY_AVAILABLE)
        self.assertFalse(pressed_ctrl_v(keybd))
        self.assertEqual(board.contents(), before, "the clipboard is back before the paste result returns")
        self.assertEqual(TextInjector.last_injected_text, "dictated words")

        reset_injector_state()
        board = MemoryClipboard([(cs.CF_UNICODETEXT, text_bytes("user text"))])
        calls = []

        def resolve_then_user_copies(_hwnd):
            calls.append(1)
            if len(calls) == 1:
                return True, 100, None
            board.other_app_copy("copied while focus moved")
            return False, 999, "Focus switched to 999"

        result, _, _ = self.paste(board, "dictated words", TimerCapture(), resolve=resolve_then_user_copies)
        self.assertEqual(result.status, InjectionStatus.FAILED_RECOVERY_AVAILABLE)
        self.assertEqual(board.text(), "copied while focus moved")

    def test_embedded_object_is_left_untouched_and_single_line_is_typed(self):
        original = [(cs.CF_UNICODETEXT, text_bytes("Word copy")), (EMBED_SOURCE, b"compound file"),
                    (OLE_PRIVATE, b"ole private")]
        board, timers = MemoryClipboard(original), TimerCapture()
        seq = board.seq
        result, keybd, typing = self.paste(board, "single line dictation", timers)
        self.assertEqual(result.status, InjectionStatus.SENT_UNVERIFIED)
        typing.assert_called_once_with("single line dictation", 100)
        self.assertFalse(pressed_ctrl_v(keybd))
        self.assertEqual(board.contents(), original)
        self.assertEqual(board.seq, seq, "the clipboard was never written")
        self.assertEqual(timers.timers, [])

    def test_embedded_object_is_rejected_before_any_format_is_rendered(self):
        board = MemoryClipboard([(HTML_FORMAT, HTML), (cs.CF_UNICODETEXT, text_bytes("x")),
                                 (EMBED_SOURCE, b"compound file")])
        with installed(board):
            snap = cs.capture()
        self.assertFalse(snap.faithful)
        self.assertIn("Embed Source", snap.reason)
        self.assertEqual([e for e in board.log if isinstance(e, tuple) and e[0] == "read"], [],
                         "no delayed-render format is requested for content that will not be restored")

    def test_text_only_platform_pastes_without_restore_when_clipboard_unreadable(self):
        timers = TimerCapture()
        with ExitStack() as stack:
            keybd, typing = target_patches(stack, timers=timers)
            stack.enter_context(patch.object(TextInjector, "_uses_native_clipboard", return_value=False))
            stack.enter_context(patch.object(TextInjector, "_safe_clipboard_paste", return_value=None))
            stack.enter_context(patch.object(TextInjector, "_safe_clipboard_copy", return_value=True))
            result = TextInjector.inject_with_status("dictated words", target_hwnd=100)
        self.assertEqual(result.status, InjectionStatus.SENT_UNVERIFIED)
        self.assertTrue(pressed_ctrl_v(keybd))
        typing.assert_not_called()
        self.assertEqual(timers.timers, [], "nothing captured, so nothing to restore")

    def test_embedded_object_with_multiline_text_is_held_for_copy_last(self):
        original = [(cs.CF_UNICODETEXT, text_bytes("Word copy")), (EMBED_SOURCE, b"compound file")]
        board = MemoryClipboard(original)
        result, keybd, typing = self.paste(board, "line one\nline two", TimerCapture())
        self.assertEqual(result.status, InjectionStatus.FAILED_RECOVERY_AVAILABLE)
        self.assertIn("Copy Last", result.error_message)
        typing.assert_not_called()
        self.assertFalse(pressed_ctrl_v(keybd))
        self.assertEqual(board.contents(), original)
        self.assertEqual(TextInjector.last_injected_text, "line one\nline two")

    def test_unreadable_handle_without_equivalent_is_not_replaced(self):
        original = [(cs.CF_UNICODETEXT, text_bytes("chart")), (cs.CF_BITMAP, None)]
        board = MemoryClipboard(original)
        result, keybd, typing = self.paste(board, "short line", TimerCapture())
        typing.assert_called_once()
        self.assertFalse(pressed_ctrl_v(keybd))
        self.assertEqual(board.contents(), original)

    def test_busy_clipboard_at_restore_writes_nothing(self):
        board, timers = MemoryClipboard([(cs.CF_UNICODETEXT, text_bytes("user text"))]), TimerCapture()
        self.paste(board, "dictated words", timers)
        board.held_by_other_app = True
        with patch.object(cs, "OPEN_RETRY_SECONDS", 0.0):
            self.fire(board, timers)
        self.assertEqual(board.text(), "dictated words")

    def test_back_to_back_pastes_restore_the_original(self):
        board, timers = MemoryClipboard([(cs.CF_UNICODETEXT, text_bytes("user text"))]), TimerCapture()
        self.paste(board, "first dictation", timers)
        self.paste(board, "second dictation", timers)
        self.assertTrue(timers.timers[0].cancelled)
        self.fire(board, timers, index=0)  # a cancelled timer that fired anyway is a no-op
        self.assertEqual(board.text(), "second dictation")
        self.fire(board, timers, index=1)
        self.assertEqual(board.text(), "user text")

    def test_empty_clipboard_is_restored_empty(self):
        board, timers = MemoryClipboard([]), TimerCapture()
        self.paste(board, "dictated words", timers)
        self.fire(board, timers)
        self.assertEqual(board.contents(), [])

    def test_copy_last_during_hold_is_never_overwritten(self):
        board, timers = MemoryClipboard([(cs.CF_UNICODETEXT, text_bytes("user text"))]), TimerCapture()
        self.paste(board, "dictated words", timers)
        with installed(board), patch.object(TextInjector, "_uses_native_clipboard", return_value=True):
            self.assertTrue(TextInjector.re_copy_last())
        self.fire(board, timers)
        self.assertEqual(board.text(), "dictated words", "Copy Last is the user's own copy")


@unittest.skipUnless(sys.platform == "win32", "real Windows clipboard")
class RealClipboardRestoreTests(unittest.TestCase):
    """Same scenarios on the real clipboard; the user's clipboard is put back afterwards."""

    @classmethod
    def setUpClass(cls):
        import win32clipboard
        cls.wc = win32clipboard
        cls.html = win32clipboard.RegisterClipboardFormat("HTML Format")
        cls.rtf = win32clipboard.RegisterClipboardFormat("Rich Text Format")
        cls.embed = win32clipboard.RegisterClipboardFormat("Embed Source")
        cls.saved = cs.capture()

    @classmethod
    def tearDownClass(cls):
        if cls.saved.faithful:
            cs.write_snapshot(cls.saved)

    def setUp(self):
        reset_injector_state()

    def put(self, items):
        self.assertTrue(cs.write_snapshot(ClipboardSnapshot(
            items=tuple((fmt, "global", data) for fmt, data in items), faithful=True)))
        return cs.current_sequence()

    def real_paste(self, text, **kw):
        with ExitStack() as stack:
            keybd, typing = target_patches(stack, **kw)
            result = TextInjector.inject_with_status(text, target_hwnd=100)
        return result, keybd, typing

    def wait_for_restore(self, expected_text, timeout=5.0):
        deadline = time.monotonic() + timeout
        snap = cs.capture()
        while snap.text() != expected_text and time.monotonic() < deadline:
            time.sleep(0.1)
            snap = cs.capture()
        return snap

    @staticmethod
    def payload(snap, fmt):
        data = snap.data(fmt)
        return None if data is None else data.rstrip(b"\0")

    def test_plain_text_returns_after_the_real_hold(self):
        self.put([(cs.CF_UNICODETEXT, text_bytes("FP real plain text"))])
        result, keybd, _ = self.real_paste("dictated into the real clipboard")
        self.assertTrue(pressed_ctrl_v(keybd))
        self.assertEqual(cs.capture().text(), "dictated into the real clipboard")
        self.assertEqual(self.wait_for_restore("FP real plain text").text(), "FP real plain text")

    def test_html_rtf_and_image_return_unchanged(self):
        dib = tiny_dib()
        self.put([(cs.CF_UNICODETEXT, text_bytes("FP rich")), (self.html, HTML), (self.rtf, RTF), (cs.CF_DIB, dib)])
        before = cs.capture()
        self.assertTrue(before.faithful, before.reason)
        self.real_paste("dictated over rich content")
        after = self.wait_for_restore("FP rich")
        self.assertEqual(after.text(), "FP rich")
        for fmt in (self.html, self.rtf, cs.CF_DIB):
            self.assertEqual(self.payload(after, fmt), self.payload(before, fmt), f"format {fmt}")

    def test_newer_real_copy_is_kept(self):
        self.put([(cs.CF_UNICODETEXT, text_bytes("FP original"))])
        self.real_paste("dictated then superseded")
        self.wc.OpenClipboard()
        try:
            self.wc.EmptyClipboard()
            self.wc.SetClipboardText("FP newer user copy", self.wc.CF_UNICODETEXT)
        finally:
            self.wc.CloseClipboard()
        time.sleep(2.6)  # past the 1.8 s hold
        self.assertEqual(cs.capture().text(), "FP newer user copy")

    def test_focus_loss_puts_rich_content_back_immediately(self):
        self.put([(cs.CF_UNICODETEXT, text_bytes("FP focus")), (self.html, HTML)])
        before = cs.capture()
        lost = [(True, 100, None), (False, 999, "Focus switched to 999")]
        result, keybd, _ = self.real_paste("dictated then focus lost", focus=lost)
        self.assertEqual(result.status, InjectionStatus.FAILED_RECOVERY_AVAILABLE)
        self.assertFalse(pressed_ctrl_v(keybd))
        after = cs.capture()
        self.assertEqual(after.text(), "FP focus")
        self.assertEqual(self.payload(after, self.html), self.payload(before, self.html))

    def test_embedded_object_content_is_never_replaced(self):
        seq = self.put([(cs.CF_UNICODETEXT, text_bytes("FP object")), (self.embed, b"compound file stand-in")])
        result, keybd, typing = self.real_paste("typed instead of pasted")
        typing.assert_called_once()
        self.assertFalse(pressed_ctrl_v(keybd))
        self.assertEqual(cs.current_sequence(), seq)
        self.assertFalse(cs.capture().faithful, "embedded-object content is reported as not restorable")
        self.wc.OpenClipboard()
        try:
            self.assertEqual(self.wc.GetClipboardData(self.wc.CF_UNICODETEXT), "FP object")
            self.assertTrue(self.wc.IsClipboardFormatAvailable(self.embed))
        finally:
            self.wc.CloseClipboard()


if __name__ == "__main__":
    result = unittest.main(exit=False, verbosity=2)
    sys.exit(0 if result.result.wasSuccessful() else 1)
