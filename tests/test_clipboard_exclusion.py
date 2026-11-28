"""Verify privacy markers and single-ownership writes without touching the real clipboard."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine import clipboard_snapshot as cs


class FakeClipboardApi:
    """Records clipboard calls; stands in for the private Win32 bindings."""

    def __init__(self, busy=False, fail_set=False):
        self.busy, self.fail_set = busy, fail_set
        self.calls = []
        self.seq = 500
        registered = iter(range(0xC101, 0xC200))
        names = {}

        def register(name):
            names.setdefault(name, next(registered))
            self.calls.append(("register", name))
            return names[name]

        def empty():
            self.calls.append(("empty",))
            return True

        self.user32 = type("U", (), {"EmptyClipboard": staticmethod(empty),
                                     "RegisterClipboardFormatW": staticmethod(register)})()

    def open(self):
        if self.busy:
            raise cs.ClipboardBusy("busy")
        self.calls.append(("open",))
        return 1

    def close(self, hwnd):
        self.calls.append(("close",))
        self.seq += 3  # Windows advances the sequence number when the clipboard closes

    def sequence(self):
        return self.seq

    def write_global(self, fmt, payload):
        self.calls.append(("set", fmt, payload))
        return not self.fail_set


class ClipboardExclusionTests(unittest.TestCase):
    def write(self, api, text="dictated"):
        with patch.object(cs, "_api", return_value=api), patch.object(cs, "is_supported", return_value=True):
            return cs.write_text(text)

    def test_documented_names_and_serialized_dword_values(self):
        api = FakeClipboardApi()
        seq = self.write(api)
        self.assertEqual([c[1] for c in api.calls if c[0] == "register"], [
            "ExcludeClipboardContentFromMonitorProcessing",
            "CanIncludeInClipboardHistory", "CanUploadToCloudClipboard",
        ])
        sets = [c for c in api.calls if c[0] == "set"]
        self.assertEqual(sets[0][1], cs.CF_UNICODETEXT)
        self.assertEqual(sets[0][2], "dictated\0".encode("utf-16-le"))
        self.assertEqual([c[2] for c in sets[1:]], [bytes([1, 0, 0, 0]), bytes(4), bytes(4)])
        self.assertEqual(seq, 503, "the identity is the sequence number after the clipboard closes")

    def test_text_and_markers_are_one_ownership_operation(self):
        api = FakeClipboardApi()
        self.write(api)
        kinds = [c[0] for c in api.calls if c[0] != "register"]
        self.assertEqual(kinds[0], "open")
        self.assertEqual(kinds[1], "empty")
        self.assertEqual(kinds[-1], "close")
        self.assertEqual(kinds.count("open"), 1)
        self.assertEqual(kinds.count("close"), 1)

    def test_write_failure_closes_clipboard_and_reports_failure(self):
        api = FakeClipboardApi(fail_set=True)
        self.assertIsNone(self.write(api))
        self.assertEqual([c[0] for c in api.calls].count("close"), 1)

    def test_busy_clipboard_reports_failure_without_writing(self):
        api = FakeClipboardApi(busy=True)
        self.assertIsNone(self.write(api))
        self.assertFalse([c for c in api.calls if c[0] in ("set", "empty", "close")])


if __name__ == "__main__":
    unittest.main()
