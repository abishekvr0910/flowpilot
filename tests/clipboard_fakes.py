"""In-memory Windows clipboard for driving engine.clipboard_snapshot without the real clipboard.

Mirrors the behaviors the restore logic depends on: one owner at a time, a sequence
number that advances when a changed clipboard closes, GDI handle formats that cannot
be read as global memory, and other applications copying or holding the clipboard.
"""
from contextlib import contextmanager
from unittest.mock import patch

from engine import clipboard_snapshot as cs

HTML_FORMAT = 0xC0A0
RTF_FORMAT = 0xC0A1
PNG_FORMAT = 0xC0A2
EMBED_SOURCE = 0xC0A3
OLE_PRIVATE = 0xC0A4
NAMES = {HTML_FORMAT: "HTML Format", RTF_FORMAT: "Rich Text Format", PNG_FORMAT: "PNG",
         EMBED_SOURCE: "Embed Source", OLE_PRIVATE: "Ole Private Data"}
HANDLE_FORMATS = {cs.CF_BITMAP, cs.CF_PALETTE, cs.CF_METAFILEPICT}


def text_bytes(text):
    return (text + "\0").encode("utf-16-le")


class _User32:
    def __init__(self, board):
        self._board = board

    def EmptyClipboard(self):
        board = self._board
        assert board.is_open, "EmptyClipboard without owning the clipboard"
        board.log.append("empty")
        board.items = []
        board.dirty = True
        return True

    def RegisterClipboardFormatW(self, name):
        for fmt, known in NAMES.items():
            if known == name:
                return fmt
        fmt = 0xC100 + len(NAMES)
        NAMES[fmt] = name
        return fmt


class MemoryClipboard:
    """Implements the slice of clipboard_snapshot._Win32 the module uses."""

    def __init__(self, items=(), seq=100):
        self.items = list(items)  # (format, payload); payload None for a GDI handle
        self.seq = seq
        self.is_open = False
        self.dirty = False
        self.held_by_other_app = False
        self.log = []
        self.user32 = _User32(self)

    # -- what another application can do --------------------------------------
    def other_app_copy(self, text):
        self.items = [(cs.CF_UNICODETEXT, text_bytes(text))]
        self.seq += 1

    def text(self):
        for fmt, payload in self.items:
            if fmt == cs.CF_UNICODETEXT:
                return payload.decode("utf-16-le").split("\0")[0]
        return None

    def contents(self):
        return [(fmt, payload) for fmt, payload in self.items]

    # -- _Win32 surface ---------------------------------------------------------
    def open(self):
        if self.held_by_other_app:
            raise cs.ClipboardBusy("held by another app")
        assert not self.is_open, "clipboard opened twice"
        self.is_open = True
        self.log.append("open")
        return 1

    def close(self, hwnd):
        assert self.is_open
        self.is_open = False
        if self.dirty:
            self.seq += 1
            self.dirty = False
        self.log.append("close")

    def sequence(self):
        self.log.append("sequence")
        return self.seq

    def formats(self):
        return [fmt for fmt, _ in self.items]

    def format_name(self, fmt):
        return NAMES.get(fmt, "")

    def read_global(self, fmt):
        assert self.is_open
        self.log.append(("read", fmt))
        for item_fmt, payload in self.items:
            if item_fmt == fmt:
                return None if fmt in HANDLE_FORMATS else payload
        return None

    def read_emf(self):
        return self.read_global(cs.CF_ENHMETAFILE)

    def write_global(self, fmt, payload):
        assert self.is_open, "SetClipboardData without owning the clipboard"
        self.log.append(("set", fmt))
        self.items.append((fmt, bytes(payload)))
        self.dirty = True
        return True

    def write_emf(self, payload):
        return self.write_global(cs.CF_ENHMETAFILE, payload)


@contextmanager
def installed(board):
    with patch.object(cs, "_api", return_value=board), patch.object(cs, "is_supported", return_value=True):
        yield board
