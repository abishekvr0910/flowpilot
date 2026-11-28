"""Faithful Windows clipboard snapshot and conditional restore for automatic paste.

FlowPilot pastes a dictation by placing it on the clipboard. Before that write it
captures every clipboard format it can put back byte for byte. Afterwards it puts
them back in one clipboard ownership operation, and only while the clipboard still
holds FlowPilot's own write: same sequence number and same text, both checked with
the clipboard open, so a newer copy by the user can never be overwritten.

Content FlowPilot cannot restore exactly (embedded OLE objects, private GDI
handles, formats that fail to render, oversized data) is reported as not faithful.
The caller then leaves the clipboard untouched and delivers the text another way.
"""

import ctypes
import logging
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Optional, Tuple

logger = logging.getLogger("FlowPilot.Clipboard")

CF_TEXT = 1
CF_BITMAP = 2
CF_METAFILEPICT = 3
CF_SYLK = 4
CF_DIF = 5
CF_TIFF = 6
CF_OEMTEXT = 7
CF_DIB = 8
CF_PALETTE = 9
CF_PENDATA = 10
CF_RIFF = 11
CF_WAVE = 12
CF_UNICODETEXT = 13
CF_ENHMETAFILE = 14
CF_HDROP = 15
CF_LOCALE = 16
CF_DIBV5 = 17
CF_DSPTEXT = 0x81
REGISTERED_FORMAT_FIRST = 0xC000

# Standard formats whose clipboard handle is plain global memory.
_GLOBAL_MEMORY_FORMATS = frozenset({
    CF_TEXT, CF_SYLK, CF_DIF, CF_TIFF, CF_OEMTEXT, CF_DIB, CF_PENDATA, CF_RIFF,
    CF_WAVE, CF_UNICODETEXT, CF_HDROP, CF_LOCALE, CF_DIBV5, CF_DSPTEXT,
})
# GDI handle formats Windows recreates from a restored DIB or enhanced metafile.
_RECREATED_FROM_DIB = frozenset({CF_BITMAP, CF_PALETTE})
_RECREATED_FROM_EMF = frozenset({CF_METAFILEPICT})
_DIB_FORMATS = frozenset({CF_DIB, CF_DIBV5})
# OLE bookkeeping that points at the source app's live data object; OLE rebuilds
# it from the remaining formats when another app reads the clipboard.
_OLE_BOOKKEEPING = frozenset({"DataObject", "Ole Private Data"})
# Embedded-object and virtual-file formats need the source app's data object.
# A byte copy is not verified to paste the same object, so they are not restored.
_OLE_OBJECT_FORMATS = frozenset({
    "Embed Source", "Embedded Object", "Link Source", "Link Source Descriptor",
    "Object Descriptor", "ObjectLink", "OwnerLink", "Native", "FileContents",
})
EXCLUSION_MARKERS = (
    ("ExcludeClipboardContentFromMonitorProcessing", 1),
    ("CanIncludeInClipboardHistory", 0),
    ("CanUploadToCloudClipboard", 0),
)

# A 4K screenshot carries a DIB and a DIBV5 of about 33 MB each.
MAX_SNAPSHOT_BYTES = 256 * 1024 * 1024
MAX_SNAPSHOT_SECONDS = 1.5
OPEN_ATTEMPTS = 12
OPEN_RETRY_SECONDS = 0.025

RESTORED = "restored"
SKIPPED_NEWER_COPY = "skipped_newer_copy"
SKIPPED_BUSY = "skipped_busy"
SKIPPED_UNSUPPORTED = "skipped_unsupported"
FAILED = "failed"

_KIND_GLOBAL = "global"
_KIND_EMF = "emf"
_GMEM_MOVEABLE = 0x0002
_GMEM_ZEROINIT = 0x0040
_HWND_MESSAGE = -3


@dataclass(frozen=True)
class ClipboardSnapshot:
    """Formats captured from the clipboard, in their original order."""

    items: Tuple[Tuple[int, str, bytes], ...]
    faithful: bool
    reason: str = ""

    @classmethod
    def unsupported(cls, reason: str) -> "ClipboardSnapshot":
        return cls(items=(), faithful=False, reason=reason)

    @classmethod
    def from_text(cls, text: Optional[str]) -> "ClipboardSnapshot":
        """Text-only snapshot for platforms without native format access."""
        if text is None:
            return cls.unsupported("clipboard could not be read")
        if text == "":
            return cls(items=(), faithful=True)
        return cls(items=((CF_UNICODETEXT, _KIND_GLOBAL, _encode_text(text)),), faithful=True)

    @property
    def is_empty(self) -> bool:
        return self.faithful and not self.items

    def formats(self) -> Tuple[int, ...]:
        return tuple(fmt for fmt, _, _ in self.items)

    def data(self, fmt: int) -> Optional[bytes]:
        for item_fmt, _, payload in self.items:
            if item_fmt == fmt:
                return payload
        return None

    def text(self) -> Optional[str]:
        payload = self.data(CF_UNICODETEXT)
        return None if payload is None else _decode_text(payload)


class ClipboardBusy(RuntimeError):
    """Another application kept the clipboard open."""


def _encode_text(text: str) -> bytes:
    return (text + "\0").encode("utf-16-le")


def _decode_text(payload: bytes) -> str:
    text = payload.decode("utf-16-le", errors="replace")
    end = text.find("\0")
    return text if end < 0 else text[:end]


class _Win32:
    """Private ctypes bindings so other modules' argtypes are never changed."""

    def __init__(self):
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        u, k, g = self.user32, self.kernel32, self.gdi32
        u.OpenClipboard.argtypes = [wintypes.HWND]
        u.OpenClipboard.restype = wintypes.BOOL
        u.CloseClipboard.argtypes = []
        u.CloseClipboard.restype = wintypes.BOOL
        u.EmptyClipboard.argtypes = []
        u.EmptyClipboard.restype = wintypes.BOOL
        u.EnumClipboardFormats.argtypes = [wintypes.UINT]
        u.EnumClipboardFormats.restype = wintypes.UINT
        u.GetClipboardData.argtypes = [wintypes.UINT]
        u.GetClipboardData.restype = wintypes.HANDLE
        u.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        u.SetClipboardData.restype = wintypes.HANDLE
        u.GetClipboardSequenceNumber.argtypes = []
        u.GetClipboardSequenceNumber.restype = wintypes.DWORD
        u.GetClipboardFormatNameW.argtypes = [wintypes.UINT, wintypes.LPWSTR, ctypes.c_int]
        u.GetClipboardFormatNameW.restype = ctypes.c_int
        u.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
        u.RegisterClipboardFormatW.restype = wintypes.UINT
        u.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        u.CreateWindowExW.restype = wintypes.HWND
        u.DestroyWindow.argtypes = [wintypes.HWND]
        u.DestroyWindow.restype = wintypes.BOOL
        k.GlobalSize.argtypes = [wintypes.HGLOBAL]
        k.GlobalSize.restype = ctypes.c_size_t
        k.GlobalLock.argtypes = [wintypes.HGLOBAL]
        k.GlobalLock.restype = ctypes.c_void_p
        k.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        k.GlobalUnlock.restype = wintypes.BOOL
        k.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k.GlobalAlloc.restype = wintypes.HGLOBAL
        k.GlobalFree.argtypes = [wintypes.HGLOBAL]
        k.GlobalFree.restype = wintypes.HGLOBAL
        g.GetEnhMetaFileBits.argtypes = [wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p]
        g.GetEnhMetaFileBits.restype = wintypes.UINT
        g.SetEnhMetaFileBits.argtypes = [wintypes.UINT, ctypes.c_char_p]
        g.SetEnhMetaFileBits.restype = wintypes.HANDLE
        g.DeleteEnhMetaFile.argtypes = [wintypes.HANDLE]
        g.DeleteEnhMetaFile.restype = wintypes.BOOL

    # -- clipboard ownership -------------------------------------------------
    def open(self) -> int:
        """Open the clipboard with a private message-only owner window."""
        hwnd = self.user32.CreateWindowExW(
            0, "STATIC", None, 0, 0, 0, 0, 0, wintypes.HWND(_HWND_MESSAGE), None, None, None)
        for attempt in range(OPEN_ATTEMPTS):
            if self.user32.OpenClipboard(hwnd):
                return hwnd or 0
            time.sleep(OPEN_RETRY_SECONDS * (1 + attempt // 4))
        if hwnd:
            self.user32.DestroyWindow(hwnd)
        raise ClipboardBusy("Another application kept the clipboard open.")

    def close(self, hwnd: int) -> None:
        self.user32.CloseClipboard()
        if hwnd:
            self.user32.DestroyWindow(hwnd)

    def sequence(self) -> int:
        return int(self.user32.GetClipboardSequenceNumber())

    # -- reading ---------------------------------------------------------------
    def formats(self):
        found, fmt = [], 0
        while True:
            fmt = self.user32.EnumClipboardFormats(fmt)
            if not fmt:
                return found
            found.append(int(fmt))

    def format_name(self, fmt: int) -> str:
        if fmt < REGISTERED_FORMAT_FIRST:
            return ""
        buf = ctypes.create_unicode_buffer(256)
        length = self.user32.GetClipboardFormatNameW(fmt, buf, len(buf))
        return buf.value[:length] if length > 0 else ""

    def read_global(self, fmt: int) -> Optional[bytes]:
        handle = self.user32.GetClipboardData(fmt)
        if not handle:
            return None
        size = self.kernel32.GlobalSize(handle)
        if not size:
            return None
        pointer = self.kernel32.GlobalLock(handle)
        if not pointer:
            return None
        try:
            return ctypes.string_at(pointer, size)
        finally:
            self.kernel32.GlobalUnlock(handle)

    def read_emf(self) -> Optional[bytes]:
        handle = self.user32.GetClipboardData(CF_ENHMETAFILE)
        if not handle:
            return None
        size = self.gdi32.GetEnhMetaFileBits(handle, 0, None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if self.gdi32.GetEnhMetaFileBits(handle, size, buf) != size:
            return None
        return buf.raw

    # -- writing ---------------------------------------------------------------
    def write_global(self, fmt: int, payload: bytes) -> bool:
        handle = self.kernel32.GlobalAlloc(_GMEM_MOVEABLE | _GMEM_ZEROINIT, max(1, len(payload)))
        if not handle:
            return False
        pointer = self.kernel32.GlobalLock(handle)
        if not pointer:
            self.kernel32.GlobalFree(handle)
            return False
        try:
            ctypes.memmove(pointer, payload, len(payload))
        finally:
            self.kernel32.GlobalUnlock(handle)
        if not self.user32.SetClipboardData(fmt, handle):
            self.kernel32.GlobalFree(handle)
            return False
        return True

    def write_emf(self, payload: bytes) -> bool:
        handle = self.gdi32.SetEnhMetaFileBits(len(payload), payload)
        if not handle:
            return False
        if not self.user32.SetClipboardData(CF_ENHMETAFILE, handle):
            self.gdi32.DeleteEnhMetaFile(handle)
            return False
        return True


_API: Optional[_Win32] = None


def _api() -> _Win32:
    global _API
    if _API is None:
        _API = _Win32()
    return _API


def is_supported() -> bool:
    return sys.platform == "win32"


def _format_label(fmt: int, name: str) -> str:
    return name or f"format {fmt}"


def _plan_capture(present, names):
    """Decide how to capture each format before reading any, so content that cannot
    be restored is rejected without making the source app render its formats."""
    has_dib = any(fmt in _DIB_FORMATS for fmt in present)
    has_emf = CF_ENHMETAFILE in present
    plan = []
    for fmt in present:
        name = names.get(fmt, "")
        if name in _OLE_BOOKKEEPING:
            continue
        if (fmt in _RECREATED_FROM_DIB and has_dib) or (fmt in _RECREATED_FROM_EMF and has_emf):
            continue
        if name in _OLE_OBJECT_FORMATS:
            return None, f"embedded object ({name})"
        if fmt == CF_ENHMETAFILE:
            plan.append((fmt, _KIND_EMF, name))
        elif fmt in _GLOBAL_MEMORY_FORMATS or fmt >= REGISTERED_FORMAT_FIRST:
            plan.append((fmt, _KIND_GLOBAL, name))
        else:
            return None, _format_label(fmt, name)
    return plan, ""


def _capture_open(api: _Win32) -> ClipboardSnapshot:
    present = api.formats()
    names = {fmt: api.format_name(fmt) for fmt in present}
    plan, reason = _plan_capture(present, names)
    if plan is None:
        return ClipboardSnapshot.unsupported(reason)
    items, total, started = [], 0, time.monotonic()
    for fmt, kind, name in plan:
        if time.monotonic() - started > MAX_SNAPSHOT_SECONDS:
            return ClipboardSnapshot.unsupported("clipboard took too long to read")
        payload = api.read_emf() if kind == _KIND_EMF else api.read_global(fmt)
        if payload is None:
            return ClipboardSnapshot.unsupported(f"{_format_label(fmt, name)} could not be read")
        total += len(payload)
        if total > MAX_SNAPSHOT_BYTES:
            return ClipboardSnapshot.unsupported("clipboard content is too large")
        items.append((fmt, kind, payload))
    return ClipboardSnapshot(items=tuple(items), faithful=True)


def capture() -> ClipboardSnapshot:
    """Capture the clipboard. Never raises; failures return a not-faithful snapshot."""
    if not is_supported():
        return ClipboardSnapshot.unsupported("native clipboard access is Windows only")
    try:
        api = _api()
        hwnd = api.open()
    except ClipboardBusy:
        return ClipboardSnapshot.unsupported("clipboard is busy")
    except Exception as exc:  # pragma: no cover - defensive
        logger.debug("Clipboard capture could not open the clipboard", exc_info=True)
        return ClipboardSnapshot.unsupported(f"clipboard could not be opened ({type(exc).__name__})")
    try:
        return _capture_open(api)
    except Exception as exc:
        logger.debug("Clipboard capture failed", exc_info=True)
        return ClipboardSnapshot.unsupported(f"clipboard could not be read ({type(exc).__name__})")
    finally:
        api.close(hwnd)


def _write_markers(api: _Win32) -> None:
    for name, value in EXCLUSION_MARKERS:
        fmt = api.user32.RegisterClipboardFormatW(name)
        if fmt:
            api.write_global(fmt, value.to_bytes(4, "little"))


def write_text(text: str, exclude_from_history: bool = True) -> Optional[int]:
    """Replace the clipboard with text in one ownership operation.

    Returns the clipboard sequence number that identifies this write, or None when
    the clipboard could not be written. Windows advances the number when the
    clipboard closes (readers never change it), so it is read right after closing;
    restore also compares the text, which covers a copy landing in that instant.
    """
    if not is_supported():
        return None
    api = _api()
    try:
        hwnd = api.open()
    except ClipboardBusy:
        return None
    written = False
    try:
        written = bool(api.user32.EmptyClipboard()) and api.write_global(CF_UNICODETEXT, _encode_text(text))
        if written and exclude_from_history:
            _write_markers(api)
    finally:
        api.close(hwnd)
    return api.sequence() if written else None


def current_sequence() -> Optional[int]:
    if not is_supported():
        return None
    try:
        return _api().sequence()
    except Exception:
        return None


def _read_text_open(api: _Win32) -> Optional[str]:
    payload = api.read_global(CF_UNICODETEXT)
    return None if payload is None else _decode_text(payload)


def _write_snapshot_open(api: _Win32, snapshot: ClipboardSnapshot) -> bool:
    if not api.user32.EmptyClipboard():
        return False
    ok = True
    for fmt, kind, payload in snapshot.items:
        written = api.write_emf(payload) if kind == _KIND_EMF else api.write_global(fmt, payload)
        ok = ok and written
    return ok


def restore_if_unchanged(snapshot: ClipboardSnapshot, expected_sequence: Optional[int],
                         expected_text: Optional[str]) -> str:
    """Put the snapshot back only if the clipboard still holds FlowPilot's write.

    The sequence and text comparison and the restore happen while FlowPilot holds
    the clipboard open, so another application cannot copy in between.
    """
    if not snapshot.faithful:
        return SKIPPED_UNSUPPORTED
    if not is_supported() or expected_sequence is None:
        return FAILED
    api = _api()
    try:
        hwnd = api.open()
    except ClipboardBusy:
        logger.info("Clipboard restore skipped: another application kept the clipboard open.")
        return SKIPPED_BUSY
    try:
        if api.sequence() != expected_sequence:
            logger.info("Clipboard restore skipped: the clipboard changed after FlowPilot's paste.")
            return SKIPPED_NEWER_COPY
        if expected_text is not None and _read_text_open(api) != expected_text:
            logger.info("Clipboard restore skipped: the clipboard no longer holds the dictation.")
            return SKIPPED_NEWER_COPY
        if not _write_snapshot_open(api, snapshot):
            logger.warning("Clipboard restore was incomplete.")
            return FAILED
        return RESTORED
    except Exception:
        logger.warning("Clipboard restore failed.", exc_info=True)
        return FAILED
    finally:
        api.close(hwnd)


def write_snapshot(snapshot: ClipboardSnapshot) -> bool:
    """Unconditionally place a faithful snapshot on the clipboard (test and probe use)."""
    if not snapshot.faithful or not is_supported():
        return False
    api = _api()
    try:
        hwnd = api.open()
    except ClipboardBusy:
        return False
    try:
        return _write_snapshot_open(api, snapshot)
    finally:
        api.close(hwnd)
