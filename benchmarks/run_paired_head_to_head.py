"""
Paired Windows Dictation Head-to-Head Benchmark Runner (Feature 29).

Runs identical SHA-256-verified WAV recordings through VB-Cable (`CABLE Input` ->
`CABLE Output`) into an isolated disposable Windows Notepad document and measures
FlowPilot alongside external Windows dictation tools (Wispr Flow, Handy,
Whisper Flow, or custom profiles) using the exact same independent visible-delivery
observer (`benchmarks/delivery_observer.py`).

Protocol guarantees (docs/testing/WISPR_FLOW_HEAD_TO_HEAD.md & Spec 0003):
- Same VB-Cable audio route selected by device name (never fragile numeric index).
- Same isolated Notepad target window and same monotonic `time.perf_counter()` clock.
- Delivery latency decoupled from transcription accuracy (`injected_text=None` for
  symmetric observation across FlowPilot and external peers).
- Never hides timeouts, unreadable targets, partial/duplicate outputs, or errors.
- Separate offline-local vs. cloud-connected labeling; no silent claims of superiority.
- Sanitized JSON and Markdown ledgers (no local usernames or absolute user paths).
- Supports `--preflight`, `--dry-run`, live paired runs (`abba` / `interleaved` /
  `sequential`), blinded human review export (`--export-blind`), and multi-ledger
  statistical comparison (`--analyze`).
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import logging
import math
import os
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
import psutil
import sounddevice as sd
import soundfile as sf

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from benchmarks.delivery_observer import (
    DeliveryObservationRecord,
    DeliveryObserver,
    ObservedDeliveryStatus,
    summarize_observed_deliveries,
)
from benchmarks.runtime_metrics import collect_runtime_environment, percentile
from engine.audio_recorder import resample_audio
from engine.evaluation_metrics import (
    calculate_cer,
    calculate_formatted_quality_score,
    calculate_wer,
    verify_critical_facts,
)

logger = logging.getLogger("FlowPilot.PairedBenchmark")

DEFAULT_MANIFEST = PROJECT_ROOT / "docs" / "evaluation" / "EN_HI_TA_ML_REAL_VOICE_MANIFEST.json"
DEFAULT_PLAYBACK_NAME = "CABLE Input"
DEFAULT_CAPTURE_NAME = "CABLE Output"
PRIMARY_P95_MIN_PAIRED_TRIALS = 100


# ---------------------------------------------------------------------------
# Tool definitions & Windows hotkey dispatch
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ToolProfile:
    """Declarative profile for a Windows dictation tool under evaluation."""
    id: str
    display_name: str
    hotkey: str
    mode: str  # "toggle" | "hold" | "manual"
    process_names: Tuple[str, ...]
    network_mode: str  # "offline_local" | "cloud_connected" | "unknown"
    settings_note: str = ""
    version_override: Optional[str] = None


BUILTIN_TOOL_PROFILES: Dict[str, ToolProfile] = {
    "flowpilot": ToolProfile(
        id="flowpilot",
        display_name="FlowPilot",
        hotkey="f9",
        mode="toggle",
        process_names=("flowpilot.exe",),
        network_mode="offline_local",
        settings_note="default local offline Whisper base (CPU int8, manual stop)",
    ),
    "wispr_flow": ToolProfile(
        id="wispr_flow",
        display_name="Wispr Flow",
        hotkey="ctrl+win",
        mode="hold",
        process_names=("wispr flow.exe", "wispr flow helper.exe"),
        network_mode="cloud_connected",
        settings_note="default connected cloud dictation",
    ),
    "handy": ToolProfile(
        id="handy",
        display_name="Handy",
        hotkey="ctrl+space",
        mode="hold",
        process_names=("handy.exe",),
        network_mode="offline_local",
        settings_note="default local offline dictation (no cloud post-processing)",
    ),
    "whisper_flow": ToolProfile(
        id="whisper_flow",
        display_name="Whisper Flow (Butterfly AI)",
        hotkey="manual",
        mode="manual",
        process_names=("whisperflow.exe", "whisper flow.exe"),
        network_mode="offline_local",
        settings_note="default offline Windows build (record exact publisher/build)",
    ),
}


_VK_MAP: Dict[str, int] = {
    "ctrl": 0xA2,      # VK_LCONTROL
    "lctrl": 0xA2,
    "rctrl": 0xA3,
    "shift": 0xA0,     # VK_LSHIFT
    "lshift": 0xA0,
    "rshift": 0xA1,
    "alt": 0xA4,       # VK_LMENU
    "lalt": 0xA4,
    "ralt": 0xA5,
    "win": 0x5B,       # VK_LWIN
    "lwin": 0x5B,
    "rwin": 0x5C,
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "capslock": 0x14,
    "insert": 0x2D,
    "delete": 0x2E,
    "pause": 0x13,
    "scrolllock": 0x91,
}
for _i in range(1, 25):
    _VK_MAP[f"f{_i}"] = 0x6F + _i
for _ch in "abcdefghijklmnopqrstuvwxyz":
    _VK_MAP[_ch] = ord(_ch.upper())
for _d in "0123456789":
    _VK_MAP[_d] = ord(_d)

_EXTENDED_VKS = frozenset({0x5B, 0x5C, 0xA3, 0xA5, 0x2D, 0x2E})


def parse_hotkey_tokens(hotkey: str) -> List[int]:
    """Parse a shortcut string like 'ctrl+win' or 'f9' into Windows VK codes."""
    raw = (hotkey or "").strip().lower()
    if not raw or raw == "manual":
        return []
    tokens = [tok.strip() for tok in raw.split("+") if tok.strip()]
    if not tokens:
        raise ValueError(f"Empty hotkey specification: {hotkey!r}")
    vks: List[int] = []
    for tok in tokens:
        if tok not in _VK_MAP:
            raise ValueError(f"Unsupported key token {tok!r} in hotkey {hotkey!r}")
        vks.append(_VK_MAP[tok])
    return vks


class _KeybdInput(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HardwareInput(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_ulong),
        ("wParamL", ctypes.c_ushort),
        ("wParamH", ctypes.c_ushort),
    ]


class _InputUnion(ctypes.Union):
    _fields_ = [("mi", _MouseInput), ("ki", _KeybdInput), ("hi", _HardwareInput)]


class _Input(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _InputUnion)]


def _send_vk_event(vk: int, key_up: bool = False) -> None:
    """Dispatch one Win32 SendInput keyboard event with hardware scan code."""
    if sys.platform != "win32":
        raise RuntimeError("Win32 SendInput hotkey dispatch requires Windows.")
    user32 = ctypes.windll.user32
    scan = int(user32.MapVirtualKeyW(vk, 0))
    flags = 0x0002 if key_up else 0x0000  # KEYEVENTF_KEYUP
    if vk in _EXTENDED_VKS:
        flags |= 0x0001  # KEYEVENTF_EXTENDEDKEY
    inp = _Input()
    inp.type = 1  # INPUT_KEYBOARD
    inp.union.ki = _KeybdInput(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    sent = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_Input))
    if sent != 1:
        raise OSError(f"SendInput failed for vk=0x{vk:02X} (key_up={key_up})")


class HotkeyDriver:
    """Safe press/release driver that guarantees keys are always released."""

    def __init__(self, sender: Callable[[int, bool], None] = _send_vk_event):
        self._sender = sender
        self._held: List[int] = []

    def press_down(self, vks: Sequence[int], inter_key_delay_sec: float = 0.015) -> None:
        for vk in vks:
            self._sender(vk, False)
            self._held.append(vk)
            if inter_key_delay_sec > 0 and len(vks) > 1:
                time.sleep(inter_key_delay_sec)

    def release_all(self, inter_key_delay_sec: float = 0.015) -> None:
        while self._held:
            vk = self._held.pop()
            try:
                self._sender(vk, True)
            except Exception:
                logger.exception("Failed releasing vk=0x%02X", vk)
            if inter_key_delay_sec > 0 and self._held:
                time.sleep(inter_key_delay_sec)

    def tap(self, vks: Sequence[int], hold_sec: float = 0.045) -> None:
        try:
            self.press_down(vks)
            if hold_sec > 0:
                time.sleep(hold_sec)
        finally:
            self.release_all()


# ---------------------------------------------------------------------------
# Audio routing (VB-Cable discovery by name + loopback verification)
# ---------------------------------------------------------------------------

def find_audio_device_by_name(
    name_substring: str,
    direction: str,
    devices: Optional[Sequence[Dict[str, Any]]] = None,
    hostapis: Optional[Sequence[Dict[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Resolve an audio device by name substring, never by fragile numeric index.
    Prefers Windows WASAPI and standard stereo/mono endpoints over 16ch aliases.
    """
    if direction not in ("input", "output"):
        raise ValueError(f"direction must be 'input' or 'output', got {direction!r}")
    all_devices = list(sd.query_devices()) if devices is None else list(devices)
    all_apis = list(sd.query_hostapis()) if hostapis is None else list(hostapis)
    channel_key = "max_input_channels" if direction == "input" else "max_output_channels"
    needle = name_substring.strip().casefold()

    candidates: List[Tuple[Tuple[int, int, int, int], Dict[str, Any]]] = []
    for idx, dev in enumerate(all_devices):
        if int(dev.get(channel_key, 0)) <= 0:
            continue
        dev_name = str(dev.get("name", ""))
        if needle not in dev_name.casefold():
            continue
        api_idx = int(dev.get("hostapi", -1))
        api_name = str(all_apis[api_idx].get("name", "")) if 0 <= api_idx < len(all_apis) else ""
        api_lower = api_name.lower()
        if "wasapi" in api_lower:
            api_rank = 0
        elif "directsound" in api_lower:
            api_rank = 1
        elif "mme" in api_lower:
            api_rank = 2
        else:
            api_rank = 3
        # Avoid "CABLE In 16ch" when looking for standard "CABLE Input"
        alias_penalty = 1 if ("16ch" in dev_name.lower() and "16ch" not in needle) else 0
        # Prefer 2ch/1ch WASAPI endpoint over 16ch virtual mirror
        ch_count = int(dev.get(channel_key, 0))
        ch_penalty = 0 if ch_count <= 2 else 1
        enriched = dict(dev)
        enriched["index"] = int(dev.get("index", idx))
        enriched["hostapi_name"] = api_name
        candidates.append(((api_rank, alias_penalty, ch_penalty, enriched["index"]), enriched))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def verify_vbcable_loopback(
    playback_name: str = DEFAULT_PLAYBACK_NAME,
    capture_name: str = DEFAULT_CAPTURE_NAME,
    duration_sec: float = 0.6,
    sample_rate: int = 48000,
    min_rms: float = 0.02,
    min_peak: float = 0.05,
) -> Dict[str, Any]:
    """Play a 440 Hz tone to CABLE Input and verify arrival on CABLE Output."""
    out_dev = find_audio_device_by_name(playback_name, "output")
    in_dev = find_audio_device_by_name(capture_name, "input")
    result: Dict[str, Any] = {
        "passed": False,
        "playback_device": out_dev["name"] if out_dev else None,
        "playback_hostapi": out_dev["hostapi_name"] if out_dev else None,
        "capture_device": in_dev["name"] if in_dev else None,
        "capture_hostapi": in_dev["hostapi_name"] if in_dev else None,
        "sample_rate": sample_rate,
        "rms": None,
        "peak": None,
        "warnings": [],
        "error": None,
    }
    if not out_dev or not in_dev:
        result["error"] = (
            f"Missing VB-Cable endpoint(s): playback={result['playback_device']!r}, "
            f"capture={result['capture_device']!r}"
        )
        return result

    try:
        def_in, def_out = sd.default.device
        all_devs = sd.query_devices()
        if isinstance(def_out, int) and 0 <= def_out < len(all_devs):
            if "cable" in str(all_devs[def_out].get("name", "")).lower():
                result["warnings"].append(
                    "Windows default speaker output points at VB-Cable; restore physical speakers after benchmarking."
                )
        if isinstance(def_in, int) and 0 <= def_in < len(all_devs):
            if "cable" in str(all_devs[def_in].get("name", "")).lower():
                result["warnings"].append(
                    "Windows default microphone points at VB-Cable; select CABLE Output per app instead when possible."
                )
    except Exception:
        pass

    try:
        sr = int(round(float(out_dev.get("default_samplerate", sample_rate)))) or sample_rate
        in_sr = int(round(float(in_dev.get("default_samplerate", sr)))) or sr
        sr = sr if sr == in_sr else sample_rate
        result["sample_rate"] = sr
        t = np.arange(int(sr * duration_sec), dtype=np.float32) / float(sr)
        tone = (0.25 * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)
        out_ch = min(2, max(1, int(out_dev["max_output_channels"])))
        in_ch = min(2, max(1, int(in_dev["max_input_channels"])))
        tx = np.column_stack([tone] * out_ch) if out_ch > 1 else tone

        recorded = sd.playrec(
            tx,
            samplerate=sr,
            channels=in_ch,
            device=(in_dev["index"], out_dev["index"]),
            dtype="float32",
            blocking=True,
        )
        mono = np.mean(recorded, axis=1) if recorded.ndim > 1 else recorded
        # Drop the initial 80ms buffer ramp before computing RMS
        trim = min(len(mono) // 4, int(0.08 * sr))
        active = mono[trim:] if len(mono) > trim else mono
        rms = float(np.sqrt(np.mean(np.square(active)))) if len(active) else 0.0
        peak = float(np.max(np.abs(active))) if len(active) else 0.0
        result["rms"] = round(rms, 5)
        result["peak"] = round(peak, 5)
        result["passed"] = rms >= min_rms and peak >= min_peak
        if not result["passed"]:
            result["error"] = (
                f"Loopback signal too quiet (rms={rms:.5f}, peak={peak:.5f}); "
                "check Windows Sound mixer for CABLE Input/Output mute or volume."
            )
    except Exception as exc:
        result["error"] = f"Loopback probe failed: {exc}"
    return result


def play_wav_to_device(wav_path: Path, playback_device: Dict[str, Any]) -> Dict[str, Any]:
    """Play a WAV file cleanly into the named playback device (resampled to device rate)."""
    audio, orig_sr = sf.read(str(wav_path), dtype="float32")
    if audio.ndim > 1:
        audio = np.mean(audio, axis=1).astype(np.float32)
    target_sr = int(round(float(playback_device.get("default_samplerate", 48000)))) or 48000
    if int(orig_sr) != target_sr:
        audio = resample_audio(audio, int(orig_sr), target_sr)
    out_ch = min(2, max(1, int(playback_device.get("max_output_channels", 2))))
    buf = np.column_stack([audio] * out_ch) if out_ch > 1 else audio
    t_start = time.perf_counter()
    sd.play(buf, samplerate=target_sr, device=playback_device["index"], blocking=True)
    t_end = time.perf_counter()
    return {
        "orig_sample_rate": int(orig_sr),
        "playback_sample_rate": target_sr,
        "audio_duration_sec": round(len(audio) / float(target_sr), 4),
        "wall_playback_sec": round(t_end - t_start, 4),
    }


# ---------------------------------------------------------------------------
# Process resource & version inspection (sanitized — no user paths!)
# ---------------------------------------------------------------------------

def _read_pe_version(exe_path: str) -> Optional[str]:
    if sys.platform != "win32" or not exe_path or not os.path.isfile(exe_path):
        return None
    try:
        import win32api
        info = win32api.GetFileVersionInfo(exe_path, "\\")
        ms = info["FileVersionMS"]
        ls = info["FileVersionLS"]
        return f"{win32api.HIWORD(ms)}.{win32api.LOWORD(ms)}.{win32api.HIWORD(ls)}.{win32api.LOWORD(ls)}"
    except Exception:
        return None


def sample_tool_processes(
    process_names: Sequence[str],
    cmdline_hints: Sequence[str] = (),
) -> Dict[str, Any]:
    """Snapshot process count, combined RSS (MB), CPU seconds, and version.

    Memory and CPU cover each matched process and all of its descendants: an app whose
    UI runs in child processes (Tauri/WebView2, Electron) is measured whole.
    """
    targets = {name.lower() for name in process_names}
    hints = tuple(h.lower() for h in cmdline_hints if h)
    pids: List[int] = []
    rss_bytes = 0
    cpu_sec = 0.0
    detected_version: Optional[str] = None
    source_mode = False
    counted: set = set()

    def _count(p: "psutil.Process") -> None:
        nonlocal rss_bytes, cpu_sec
        if p.pid in counted:
            return
        counted.add(p.pid)
        rss_bytes += int(p.memory_info().rss)
        ct = p.cpu_times()
        cpu_sec += float(ct.user + ct.system)

    for proc in psutil.process_iter(["pid", "name"]):
        try:
            pname = (proc.info.get("name") or "").lower()
            matched_exe = pname in targets
            matched_py = False
            if not matched_exe and hints and pname in ("python.exe", "pythonw.exe"):
                try:
                    cmdline = " ".join(proc.cmdline()).lower()
                    matched_py = any(h in cmdline for h in hints)
                except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                    matched_py = False
            if not (matched_exe or matched_py):
                continue
            pids.append(int(proc.info["pid"]))
            _count(proc)
            for child in proc.children(recursive=True):
                try:
                    _count(child)
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue
            if matched_py:
                source_mode = True
            elif detected_version is None:
                try:
                    detected_version = _read_pe_version(proc.exe())
                except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                    pass
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    if detected_version is None and source_mode:
        try:
            from engine import __version__ as _src_ver
            detected_version = f"{_src_ver}-source"
        except Exception:
            detected_version = "source"
    return {
        "process_count": len(pids),
        "tree_process_count": len(counted),
        "rss_mb": round(rss_bytes / 1048576.0, 2) if pids else None,
        "cpu_time_sec": round(cpu_sec, 4) if pids else None,
        "detected_version": detected_version,
    }


def _tool_cmdline_hints(tool_id: str) -> Tuple[str, ...]:
    return ("desktop_app.py",) if tool_id == "flowpilot" else ()


# ---------------------------------------------------------------------------
# Corpus loading, hashing, and counterbalanced scheduling
# ---------------------------------------------------------------------------

@dataclass
class FixtureItem:
    item_id: str
    language: str
    group: str
    spoken_reference: str
    formatted_reference: str
    speaker_id: str
    audio_path: Path
    audio_rel_path: str
    wav_sha256: str
    duration_sec: Optional[float]
    expected_identifiers: List[str] = field(default_factory=list)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _safe_relative_path(path: Path, root: Path = PROJECT_ROOT) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.name


def load_corpus_fixtures(
    manifest_path: Path,
    languages: Optional[Sequence[str]] = None,
    limit: Optional[int] = None,
    require_consent: bool = True,
) -> List[FixtureItem]:
    """Load consented WAV fixtures with exact SHA-256 digests from a corpus manifest."""
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "items" in raw:
        entries = raw["items"]
    elif isinstance(raw, list):
        entries = raw
    else:
        raise ValueError(f"Unsupported manifest structure in {manifest_path}")

    lang_filter = {lang.strip().lower() for lang in languages} if languages else None
    fixtures: List[FixtureItem] = []

    for entry in entries:
        lang = str(entry.get("language", "en")).strip().lower()
        if lang_filter and lang not in lang_filter:
            continue
        if require_consent and entry.get("consent_verified") is not True:
            continue
        rel = entry.get("audio_file") or entry.get("item_id")
        if not rel:
            continue
        cand = (manifest_path.parent / str(rel)).resolve()
        if not cand.is_file():
            fallback = (PROJECT_ROOT / "private" / "corpus" / lang / f"{entry['item_id']}.wav").resolve()
            cand = fallback if fallback.is_file() else cand
        if not cand.is_file():
            continue

        info = sf.info(str(cand))
        spoken_ref = str(entry.get("spoken_reference", "")).strip()
        formatted_ref = str(entry.get("formatted_reference") or spoken_ref).strip()
        exp_ids = list(entry.get("expected_identifiers") or [])
        fixtures.append(
            FixtureItem(
                item_id=str(entry["item_id"]),
                language=lang,
                group=str(entry.get("group", "general")),
                spoken_reference=spoken_ref,
                formatted_reference=formatted_ref,
                speaker_id=str(entry.get("speaker_id", "unknown")),
                audio_path=cand,
                audio_rel_path=_safe_relative_path(cand),
                wav_sha256=sha256_file(cand),
                duration_sec=round(float(info.duration), 3),
                expected_identifiers=exp_ids,
            )
        )
        if limit is not None and len(fixtures) >= limit:
            break
    return fixtures


@dataclass(frozen=True)
class ScheduledTrial:
    trial_index: int
    block_index: int
    tool_id: str
    item_id: str
    order_within_pair: int  # 0 = ran first on this item, 1 = ran second, ...


def build_paired_schedule(
    tool_ids: Sequence[str],
    item_ids: Sequence[str],
    schedule_mode: str = "abba",
    seed: int = 42,
) -> List[ScheduledTrial]:
    """
    Generate a deterministic, counterbalanced schedule across tools and fixtures.

    Modes:
    - `abba`: Splits fixtures into two halves; runs [T0..Tn] on half 1, then
      reversed [Tn..T0] on half 2. Minimizes tool-switching friction while
      counterbalancing thermal/network drift.
    - `interleaved`: For each clip, shuffles tool order randomly.
    - `sequential`: Runs all fixtures for tool 0, then all fixtures for tool 1.
    """
    if not tool_ids or not item_ids:
        return []
    rng = random.Random(seed)
    items_shuffled = list(item_ids)
    rng.shuffle(items_shuffled)

    plan: List[Tuple[int, str, str]] = []
    if schedule_mode == "interleaved":
        for clip_idx, iid in enumerate(items_shuffled):
            order = list(tool_ids)
            rng.shuffle(order)
            for tid in order:
                plan.append((clip_idx, tid, iid))
    elif schedule_mode == "abba":
        mid = max(1, len(items_shuffled) // 2)
        first_half = items_shuffled[:mid]
        second_half = items_shuffled[mid:]
        tools_forward = list(tool_ids)
        rng.shuffle(tools_forward)
        tools_reverse = list(reversed(tools_forward))
        block = 0
        for tid in tools_forward:
            block_items = list(first_half)
            rng.shuffle(block_items)
            for iid in block_items:
                plan.append((block, tid, iid))
            block += 1
        if second_half:
            for tid in tools_reverse:
                block_items = list(second_half)
                rng.shuffle(block_items)
                for iid in block_items:
                    plan.append((block, tid, iid))
                block += 1
    elif schedule_mode == "sequential":
        for block, tid in enumerate(tool_ids):
            block_items = list(items_shuffled)
            rng.shuffle(block_items)
            for iid in block_items:
                plan.append((block, tid, iid))
    else:
        raise ValueError(f"Unknown schedule_mode: {schedule_mode!r}")

    seen_per_item: Dict[str, int] = {}
    scheduled: List[ScheduledTrial] = []
    for idx, (blk, tid, iid) in enumerate(plan):
        pos = seen_per_item.get(iid, 0)
        seen_per_item[iid] = pos + 1
        scheduled.append(
            ScheduledTrial(
                trial_index=idx,
                block_index=blk,
                tool_id=tid,
                item_id=iid,
                order_within_pair=pos,
            )
        )
    return scheduled


# ---------------------------------------------------------------------------
# Scoring, statistical aggregation, and blinded review export
# ---------------------------------------------------------------------------

def score_observed_text(
    observed_text: str,
    fixture: FixtureItem,
) -> Dict[str, Any]:
    """Score observed visible text against spoken and formatted references."""
    cleaned = observed_text.strip()
    spoken_wer = calculate_wer(fixture.spoken_reference, cleaned, fixture.language)
    written_wer = calculate_wer(fixture.formatted_reference, cleaned, fixture.language)
    cer = calculate_cer(fixture.formatted_reference, cleaned, fixture.language)
    quality = calculate_formatted_quality_score(fixture.formatted_reference, cleaned, fixture.language)
    facts = verify_critical_facts(fixture.spoken_reference, cleaned, fixture.language)
    missing_critical = (
        facts["missing_numbers"] + facts["missing_negations"] + facts["missing_identifiers"]
    )
    added_critical = [v for vals in facts["added_entities"].values() for v in vals]

    ident_matched = None
    ident_total = len(fixture.expected_identifiers)
    if ident_total > 0:
        ident_matched = sum(1 for tok in fixture.expected_identifiers if tok in cleaned)

    return {
        "spoken_wer": spoken_wer,
        "written_wer": written_wer,
        "cer": cer,
        "formatted_quality": quality,
        "facts_preserved": bool(facts["preserved"]),
        "fact_accuracy": facts["accuracy"],
        "total_critical_entities": facts["total_critical_entities"],
        "missing_critical": missing_critical,
        "added_critical": added_critical,
        "identifier_matched": ident_matched,
        "identifier_total": ident_total,
    }


def _bootstrap_median_diff_ci(
    diffs: Sequence[float],
    n_boot: int = 1000,
    seed: int = 42,
) -> Optional[Tuple[float, float]]:
    """Non-parametric paired bootstrap 95% CI on median difference (B - A)."""
    vals = [float(x) for x in diffs]
    if len(vals) < 4:
        return None
    rng = random.Random(seed)
    n = len(vals)
    medians = [
        statistics.median(vals[rng.randrange(n)] for _ in range(n))
        for _ in range(n_boot)
    ]
    medians.sort()
    lo = medians[int(0.025 * (n_boot - 1))]
    hi = medians[int(0.975 * (n_boot - 1))]
    return (round(lo, 4), round(hi, 4))


def summarize_paired_ledger(
    trials: Sequence[Dict[str, Any]],
    tool_meta: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Aggregate per-tool and head-to-head paired outcomes transparently.
    Never drops failed/unverified/timeout trials from denominators.
    """
    by_tool: Dict[str, List[Dict[str, Any]]] = {}
    for tr in trials:
        by_tool.setdefault(str(tr["tool_id"]), []).append(tr)

    per_tool: Dict[str, Any] = {}
    for tid, rows in sorted(by_tool.items()):
        total = len(rows)
        status_counts: Dict[str, int] = {}
        for r in rows:
            st = str(r.get("delivery_status", "UNKNOWN"))
            status_counts[st] = status_counts.get(st, 0) + 1

        verified_rows = [
            r for r in rows
            if r.get("delivery_status") == ObservedDeliveryStatus.VERIFIED_FIRST_DELIVERY.value
        ]
        first_ms = [
            float(r["stop_to_first_visible_ms"])
            for r in verified_rows
            if r.get("stop_to_first_visible_ms") is not None
        ]
        settled_ms = [
            float(r["stop_to_settled_visible_ms"])
            for r in verified_rows
            if r.get("stop_to_settled_visible_ms") is not None
        ]
        spoken_wers = [float(r["spoken_wer"]) for r in verified_rows if r.get("spoken_wer") is not None]
        written_wers = [float(r["written_wer"]) for r in verified_rows if r.get("written_wer") is not None]
        cers = [float(r["cer"]) for r in verified_rows if r.get("cer") is not None]
        fact_rows = [r for r in verified_rows if r.get("facts_preserved") is not None]
        fact_failures = [r for r in fact_rows if r.get("facts_preserved") is False]
        corr_secs = [
            float(r["correction_time_sec"])
            for r in rows
            if r.get("correction_time_sec") is not None
        ]
        rss_samples = [
            float(r["rss_mb_after"])
            for r in rows
            if r.get("rss_mb_after") is not None
        ]
        fg_lost = sum(1 for r in rows if r.get("foreground_preserved") is False)

        meta = (tool_meta or {}).get(tid, {})
        per_tool[tid] = {
            "display_name": meta.get("display_name", tid),
            "network_mode": meta.get("network_mode", "unknown"),
            "detected_version": meta.get("detected_version"),
            "total_trials": total,
            "status_counts": status_counts,
            "verified_first_delivery_count": len(verified_rows),
            "verified_first_delivery_rate": round(len(verified_rows) / total, 4) if total else 0.0,
            "foreground_lost_count": fg_lost,
            "stop_to_first_visible_p50_ms": percentile(first_ms, 50),
            "stop_to_first_visible_p95_ms": percentile(first_ms, 95),
            "stop_to_settled_visible_p50_ms": percentile(settled_ms, 50),
            "stop_to_settled_visible_p95_ms": percentile(settled_ms, 95),
            "mean_spoken_wer_pct": round(100.0 * statistics.mean(spoken_wers), 2) if spoken_wers else None,
            "median_spoken_wer_pct": round(100.0 * statistics.median(spoken_wers), 2) if spoken_wers else None,
            "mean_written_wer_pct": round(100.0 * statistics.mean(written_wers), 2) if written_wers else None,
            "median_written_wer_pct": round(100.0 * statistics.median(written_wers), 2) if written_wers else None,
            "mean_cer_pct": round(100.0 * statistics.mean(cers), 2) if cers else None,
            "facts_preserved_count": len(fact_rows) - len(fact_failures),
            "facts_evaluated_count": len(fact_rows),
            "facts_preserved_rate": round((len(fact_rows) - len(fact_failures)) / len(fact_rows), 4) if fact_rows else None,
            "critical_fact_failures": len(fact_failures),
            "median_correction_time_sec": round(statistics.median(corr_secs), 3) if corr_secs else None,
            "mean_rss_mb": round(statistics.mean(rss_samples), 2) if rss_samples else None,
            "peak_rss_mb": round(max(rss_samples), 2) if rss_samples else None,
        }

    # Paired item-level comparisons for every pair of tools (A vs B)
    tool_list = sorted(by_tool.keys())
    if "flowpilot" in tool_list:
        tool_list.remove("flowpilot")
        tool_list.insert(0, "flowpilot")

    pairwise: List[Dict[str, Any]] = []
    for i in range(len(tool_list)):
        for j in range(i + 1, len(tool_list)):
            a_id, b_id = tool_list[i], tool_list[j]
            a_by_item = {r["item_id"]: r for r in by_tool[a_id]}
            b_by_item = {r["item_id"]: r for r in by_tool[b_id]}
            common_ids = sorted(set(a_by_item) & set(b_by_item))

            wer_wins_a = wer_wins_b = wer_ties = 0
            lat_wins_a = lat_wins_b = lat_ties = 0
            fact_wins_a = fact_wins_b = fact_ties = 0
            wer_diffs_a_minus_b: List[float] = []
            lat_diffs_a_minus_b: List[float] = []
            corr_diffs_a_minus_b: List[float] = []
            both_verified = 0

            for iid in common_ids:
                ra, rb = a_by_item[iid], b_by_item[iid]
                a_ok = ra.get("delivery_status") == ObservedDeliveryStatus.VERIFIED_FIRST_DELIVERY.value
                b_ok = rb.get("delivery_status") == ObservedDeliveryStatus.VERIFIED_FIRST_DELIVERY.value
                if a_ok and b_ok:
                    both_verified += 1
                    wa, wb = ra.get("written_wer"), rb.get("written_wer")
                    if wa is not None and wb is not None:
                        diff = float(wa) - float(wb)
                        wer_diffs_a_minus_b.append(diff)
                        if abs(diff) < 1e-6:
                            wer_ties += 1
                        elif diff < 0:
                            wer_wins_a += 1
                        else:
                            wer_wins_b += 1

                    la, lb = ra.get("stop_to_settled_visible_ms"), rb.get("stop_to_settled_visible_ms")
                    if la is not None and lb is not None:
                        ldiff = float(la) - float(lb)
                        lat_diffs_a_minus_b.append(ldiff)
                        if abs(ldiff) <= 15.0:
                            lat_ties += 1
                        elif ldiff < 0:
                            lat_wins_a += 1
                        else:
                            lat_wins_b += 1

                    fa, fb = ra.get("facts_preserved"), rb.get("facts_preserved")
                    if fa is not None and fb is not None:
                        if bool(fa) == bool(fb):
                            fact_ties += 1
                        elif fa:
                            fact_wins_a += 1
                        else:
                            fact_wins_b += 1

                ca, cb = ra.get("correction_time_sec"), rb.get("correction_time_sec")
                if ca is not None and cb is not None:
                    corr_diffs_a_minus_b.append(float(ca) - float(cb))

            pairwise.append({
                "tool_a": a_id,
                "tool_b": b_id,
                "paired_items": len(common_ids),
                "both_verified_count": both_verified,
                "sample_grade": (
                    "primary_powered" if len(common_ids) >= PRIMARY_P95_MIN_PAIRED_TRIALS else "exploratory"
                ),
                "written_wer_comparison": {
                    "a_wins": wer_wins_a,
                    "b_wins": wer_wins_b,
                    "ties": wer_ties,
                    "median_diff_a_minus_b_pct": (
                        round(100.0 * statistics.median(wer_diffs_a_minus_b), 2)
                        if wer_diffs_a_minus_b else None
                    ),
                    "bootstrap_95ci_a_minus_b_pct": (
                        [round(100.0 * x, 2) for x in ci]
                        if (ci := _bootstrap_median_diff_ci(wer_diffs_a_minus_b)) else None
                    ),
                },
                "settled_latency_comparison": {
                    "a_wins": lat_wins_a,
                    "b_wins": lat_wins_b,
                    "ties_within_15ms": lat_ties,
                    "median_diff_a_minus_b_ms": (
                        round(statistics.median(lat_diffs_a_minus_b), 2)
                        if lat_diffs_a_minus_b else None
                    ),
                    "bootstrap_95ci_a_minus_b_ms": (
                        list(ci) if (ci := _bootstrap_median_diff_ci(lat_diffs_a_minus_b)) else None
                    ),
                },
                "fact_preservation_comparison": {
                    "a_wins": fact_wins_a,
                    "b_wins": fact_wins_b,
                    "ties": fact_ties,
                },
                "correction_time_comparison": {
                    "paired_samples": len(corr_diffs_a_minus_b),
                    "median_diff_a_minus_b_sec": (
                        round(statistics.median(corr_diffs_a_minus_b), 3)
                        if corr_diffs_a_minus_b else None
                    ),
                    "bootstrap_95ci_a_minus_b_sec": (
                        list(ci) if (ci := _bootstrap_median_diff_ci(corr_diffs_a_minus_b)) else None
                    ),
                },
            })

    return {
        "per_tool": per_tool,
        "pairwise": pairwise,
    }


def export_blinded_review(
    trials: Sequence[Dict[str, Any]],
    out_review_path: Path,
    out_key_path: Path,
    seed: int = 42,
) -> Dict[str, Any]:
    """Export a blinded item-by-item review packet hiding tool identities."""
    rng = random.Random(seed)
    by_item: Dict[str, List[Dict[str, Any]]] = {}
    for tr in trials:
        by_item.setdefault(str(tr["item_id"]), []).append(tr)

    review_items = []
    key_map = {}
    for iid in sorted(by_item.keys()):
        rows = list(by_item[iid])
        if len(rows) < 2:
            continue
        rng.shuffle(rows)
        candidates = []
        item_key = {}
        for idx, row in enumerate(rows):
            label = f"Candidate {chr(ord('A') + idx)}"
            item_key[label] = row["tool_id"]
            candidates.append({
                "label": label,
                "delivery_status": row.get("delivery_status"),
                "observed_text": row.get("observed_text_delta", ""),
                "human_preferred": None,
                "notes": "",
            })
        review_items.append({
            "item_id": iid,
            "language": rows[0].get("language"),
            "written_reference": rows[0].get("formatted_reference"),
            "candidates": candidates,
        })
        key_map[iid] = item_key

    out_review_path.parent.mkdir(parents=True, exist_ok=True)
    out_key_path.parent.mkdir(parents=True, exist_ok=True)
    out_review_path.write_text(
        json.dumps({"items": review_items}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    out_key_path.write_text(
        json.dumps({"seed": seed, "unblinding_key": key_map}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {"blinded_items": len(review_items), "review_path": str(out_review_path), "key_path": str(out_key_path)}


def render_markdown_report(ledger: Dict[str, Any]) -> str:
    """Render a concise, truthful Markdown scoreboard from a paired benchmark ledger."""
    summary = ledger.get("summary") or summarize_paired_ledger(
        ledger.get("trials", []), ledger.get("tools", {})
    )
    env = ledger.get("environment", {})
    lines = [
        f"# Paired Windows Dictation Benchmark Report (`{ledger.get('run_id', 'unnamed')}`)",
        "",
        f"- **Date:** {ledger.get('timestamp', 'unknown')}",
        f"- **Manifest:** `{ledger.get('manifest', 'unknown')}` | **Schedule:** `{ledger.get('schedule_mode')}` (seed `{ledger.get('seed')}`)",
        f"- **Host:** {env.get('cpu_model', 'unknown')} ({env.get('physical_cores')}C/{env.get('logical_processors')}T, {env.get('ram_total_mb')} MB RAM, {env.get('os')} {env.get('os_release')})",
        f"- **FlowPilot source commit:** `{env.get('source', {}).get('commit')}` (dirty={env.get('source', {}).get('worktree_dirty')})",
        f"- **Audio route:** `{ledger.get('audio_route', {}).get('playback_device')}` -> `{ledger.get('audio_route', {}).get('capture_device')}`",
        "",
        "## Per-Tool Summary",
        "",
        "| Tool | Mode | Version | Trials | Verified 1st-Attempt | First Visible p50 / p95 (ms) | Settled p50 / p95 (ms) | Mean Written WER | Facts Preserved | Peak RSS (MB) |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for tid, row in summary["per_tool"].items():
        v_rate = f"{row['verified_first_delivery_count']}/{row['total_trials']} ({row['verified_first_delivery_rate']*100:.1f}%)"
        f_lat = f"{row['stop_to_first_visible_p50_ms']} / {row['stop_to_first_visible_p95_ms']}"
        s_lat = f"{row['stop_to_settled_visible_p50_ms']} / {row['stop_to_settled_visible_p95_ms']}"
        wer = f"{row['mean_written_wer_pct']}%" if row["mean_written_wer_pct"] is not None else "n/a"
        facts = (
            f"{row['facts_preserved_count']}/{row['facts_evaluated_count']}"
            if row["facts_evaluated_count"] else "n/a"
        )
        rss = f"{row['peak_rss_mb']}" if row["peak_rss_mb"] is not None else "n/a"
        lines.append(
            f"| **{row['display_name']}** (`{tid}`) | `{row['network_mode']}` | `{row.get('detected_version') or 'unknown'}` "
            f"| {row['total_trials']} | {v_rate} | {f_lat} | {s_lat} | {wer} | {facts} | {rss} |"
        )

    lines.extend(["", "## Pairwise Head-to-Head Comparisons", ""])
    if not summary["pairwise"]:
        lines.append("_Single-tool ledger — run a second tool on the same manifest and use `--analyze` to compute paired deltas._")
    for pair in summary["pairwise"]:
        a, b = pair["tool_a"], pair["tool_b"]
        wc = pair["written_wer_comparison"]
        lc = pair["settled_latency_comparison"]
        fc = pair["fact_preservation_comparison"]
        lines.extend([
            f"### `{a}` vs `{b}` ({pair['paired_items']} paired clips; {pair['both_verified_count']} both verified; grade: `{pair['sample_grade']}`)",
            "",
            f"- **Written WER (lower is better):** `{a}` wins **{wc['a_wins']}**, `{b}` wins **{wc['b_wins']}**, ties **{wc['ties']}** | median diff (`{a}` - `{b}`): `{wc['median_diff_a_minus_b_pct']}%` (95% bootstrap CI: `{wc['bootstrap_95ci_a_minus_b_pct']}`)",
            f"- **Settled Visible Latency (lower is better):** `{a}` wins **{lc['a_wins']}**, `{b}` wins **{lc['b_wins']}**, ties (±15ms) **{lc['ties_within_15ms']}** | median diff (`{a}` - `{b}`): `{lc['median_diff_a_minus_b_ms']} ms` (95% bootstrap CI: `{lc['bootstrap_95ci_a_minus_b_ms']}`)",
            f"- **Critical Facts Preserved:** `{a}` wins **{fc['a_wins']}**, `{b}` wins **{fc['b_wins']}**, ties **{fc['ties']}**",
            "",
        ])

    lines.extend([
        "## Evidence Boundaries",
        "",
        f"- Primary p95 latency claims require at least **{PRIMARY_P95_MIN_PAIRED_TRIALS}** paired trials; smaller runs are labeled `exploratory`.",
        "- Offline-local and cloud-connected tools are labeled explicitly and must not be conflated.",
        "- Unverified, timed-out, or focus-lost trials remain in the denominator above.",
        "",
    ])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Live Windows Notepad target adapter & single-trial executor
# ---------------------------------------------------------------------------

def _reset_notepad_buffer(hwnd: int, marker: str) -> bool:
    """Clear the isolated test Notepad edit control and place the caret at the end."""
    import win32con
    import win32gui
    from engine.text_injector import TextInjector

    edit = TextInjector._find_edit_control(hwnd)
    if not edit or edit == hwnd or not win32gui.IsWindow(edit):
        return False
    win32gui.SendMessage(edit, win32con.WM_SETTEXT, 0, marker)
    actual = TextInjector.read_window_buffer(hwnd)
    end_pos = len(actual) if actual is not None else len(marker)
    win32gui.SendMessage(edit, win32con.EM_SETSEL, end_pos, end_pos)
    return True


def _foreground_process_name() -> Optional[str]:
    if sys.platform != "win32":
        return None
    try:
        import win32gui
        import win32process
        fg = win32gui.GetForegroundWindow()
        if not fg:
            return None
        _, pid = win32process.GetWindowThreadProcessId(fg)
        return psutil.Process(int(pid)).name() if pid else None
    except Exception:
        return None


def run_single_live_trial(
    scheduled: ScheduledTrial,
    tool: ToolProfile,
    fixture: FixtureItem,
    hwnd: int,
    playback_device: Dict[str, Any],
    hotkey_driver: HotkeyDriver,
    pre_play_delay_sec: float = 0.25,
    post_play_delay_sec: float = 0.25,
    observe_timeout_sec: float = 12.0,
    settle_window_sec: float = 0.35,
    measure_correction_time: bool = False,
) -> Dict[str, Any]:
    """Execute one controlled live trial against the isolated Notepad target."""
    import win32gui
    from engine.text_injector import TextInjector
    from tests.notepad_harness import focus_notepad_document

    trial_id = f"t{scheduled.trial_index:03d}-{tool.id}-{fixture.item_id}"
    marker = f"[{trial_id}] | "

    rss_before = sample_tool_processes(tool.process_names, _tool_cmdline_hints(tool.id))
    if not focus_notepad_document(hwnd):
        return {
            "trial_id": trial_id,
            "trial_index": scheduled.trial_index,
            "block_index": scheduled.block_index,
            "order_within_pair": scheduled.order_within_pair,
            "tool_id": tool.id,
            "item_id": fixture.item_id,
            "language": fixture.language,
            "group": fixture.group,
            "wav_sha256": fixture.wav_sha256,
            "audio_rel_path": fixture.audio_rel_path,
            "spoken_reference": fixture.spoken_reference,
            "formatted_reference": fixture.formatted_reference,
            "delivery_status": ObservedDeliveryStatus.SAFE_REFUSAL.value,
            "stop_to_first_visible_ms": None,
            "stop_to_settled_visible_ms": None,
            "observed_text_delta": "",
            "foreground_preserved": False,
            "foreground_process_after": _foreground_process_name(),
            "missing_data_reason": "Could not focus isolated Notepad test document before trial.",
            "rss_mb_before": rss_before["rss_mb"],
            "rss_mb_after": rss_before["rss_mb"],
            "correction_time_sec": None,
        }

    _reset_notepad_buffer(hwnd, marker)
    time.sleep(0.08)
    focus_notepad_document(hwnd)

    def reader() -> Optional[str]:
        raw = TextInjector.read_window_buffer(hwnd)
        if raw is None:
            return None
        return raw.replace("\r\n", "\n").replace("\r", "\n")

    observer = DeliveryObserver(trial_id=trial_id, target_app="notepad", target_hwnd=hwnd)
    observer.capture_baseline(reader, timeout_sec=0.5)

    vks = parse_hotkey_tokens(tool.hotkey)
    playback_info: Dict[str, Any] = {}
    t_start = time.perf_counter()
    try:
        if tool.mode == "manual" or not vks:
            print(f"\n  [MANUAL] Focus is in Notepad. Start {tool.display_name}, then press ENTER in this terminal...")
            input()
            focus_notepad_document(hwnd)
            if pre_play_delay_sec > 0:
                time.sleep(pre_play_delay_sec)
            playback_info = play_wav_to_device(fixture.audio_path, playback_device)
            if post_play_delay_sec > 0:
                time.sleep(post_play_delay_sec)
            print(f"  [MANUAL] Audio done. Stop {tool.display_name} NOW and press ENTER simultaneously...")
            input()
            t_stop = time.perf_counter()
        elif tool.mode == "hold":
            hotkey_driver.press_down(vks)
            if pre_play_delay_sec > 0:
                time.sleep(pre_play_delay_sec)
            playback_info = play_wav_to_device(fixture.audio_path, playback_device)
            if post_play_delay_sec > 0:
                time.sleep(post_play_delay_sec)
            hotkey_driver.release_all()
            t_stop = time.perf_counter()
        else:  # toggle
            hotkey_driver.tap(vks)
            if pre_play_delay_sec > 0:
                time.sleep(pre_play_delay_sec)
            playback_info = play_wav_to_device(fixture.audio_path, playback_device)
            if post_play_delay_sec > 0:
                time.sleep(post_play_delay_sec)
            hotkey_driver.tap(vks)
            t_stop = time.perf_counter()
    finally:
        hotkey_driver.release_all()

    record: DeliveryObservationRecord = observer.observe_delivery(
        stop_timestamp=t_stop,
        buffer_reader=reader,
        dispatch_timestamp=None,
        injected_text=None,  # Symmetric observation across FlowPilot and external peers
        timeout_sec=observe_timeout_sec,
        settle_window_sec=settle_window_sec,
        poll_interval_sec=0.01,
        observation_method="win32_notepad_edit",
        ignore_whitespace_only=True,
    )
    if record.status == ObservedDeliveryStatus.TIMEOUT:
        final_buf = reader()
        if final_buf is not None and final_buf != observer.baseline_text:
            record.missing_data_reason = (
                f"Buffer changed non-purely or only whitespace (baseline_len={len(observer.baseline_text)}, "
                f"final_len={len(final_buf)}); no pure non-whitespace insertion settled before deadline."
            )

    fg_now = win32gui.GetForegroundWindow()
    fg_ok = bool(fg_now and TextInjector._is_same_window_hierarchy(hwnd, fg_now))
    fg_proc = _foreground_process_name()
    rss_after = sample_tool_processes(tool.process_names, _tool_cmdline_hints(tool.id))

    scores: Dict[str, Any] = {
        "spoken_wer": None,
        "written_wer": None,
        "cer": None,
        "formatted_quality": None,
        "facts_preserved": None,
        "fact_accuracy": None,
        "total_critical_entities": None,
        "missing_critical": [],
        "added_critical": [],
        "identifier_matched": None,
        "identifier_total": len(fixture.expected_identifiers),
    }
    if record.status == ObservedDeliveryStatus.VERIFIED_FIRST_DELIVERY:
        scores = score_observed_text(record.observed_text_delta, fixture)

    correction_sec: Optional[float] = None
    if measure_correction_time:
        if (
            record.status == ObservedDeliveryStatus.VERIFIED_FIRST_DELIVERY
            and record.observed_text_delta.strip() == fixture.formatted_reference.strip()
        ):
            correction_sec = 0.0
        else:
            print(f"  [CORRECTION] Reference: {fixture.formatted_reference}")
            print(f"  [CORRECTION] Observed : {record.observed_text_delta!r}")
            print("  [CORRECTION] Repair the text in Notepad, then press ENTER when exact...")
            c0 = time.perf_counter()
            input()
            correction_sec = round(time.perf_counter() - c0, 3)

    return {
        "trial_id": trial_id,
        "trial_index": scheduled.trial_index,
        "block_index": scheduled.block_index,
        "order_within_pair": scheduled.order_within_pair,
        "tool_id": tool.id,
        "item_id": fixture.item_id,
        "language": fixture.language,
        "group": fixture.group,
        "wav_sha256": fixture.wav_sha256,
        "audio_rel_path": fixture.audio_rel_path,
        "spoken_reference": fixture.spoken_reference,
        "formatted_reference": fixture.formatted_reference,
        "delivery_status": record.status.value,
        "stop_to_first_visible_ms": (
            round(record.stop_to_first_visible_ms, 2)
            if record.stop_to_first_visible_ms is not None else None
        ),
        "stop_to_settled_visible_ms": (
            round(record.stop_to_settled_visible_ms, 2)
            if record.stop_to_settled_visible_ms is not None else None
        ),
        "observed_text_delta": record.observed_text_delta,
        "missing_data_reason": record.missing_data_reason,
        "observation_method": record.observation_method,
        "foreground_preserved": fg_ok,
        "foreground_process_after": fg_proc,
        "playback": playback_info,
        "trial_wall_sec": round(time.perf_counter() - t_start, 3),
        "rss_mb_before": rss_before["rss_mb"],
        "rss_mb_after": rss_after["rss_mb"],
        "cpu_time_delta_sec": (
            round(rss_after["cpu_time_sec"] - rss_before["cpu_time_sec"], 4)
            if rss_before["cpu_time_sec"] is not None and rss_after["cpu_time_sec"] is not None
            else None
        ),
        "correction_time_sec": correction_sec,
        **scores,
    }


# ---------------------------------------------------------------------------
# CLI helpers & entry point
# ---------------------------------------------------------------------------

def _parse_kv_overrides(items: Optional[Sequence[str]]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for entry in items or []:
        if "=" not in entry:
            raise ValueError(f"Expected TOOL=VALUE format, got {entry!r}")
        k, v = entry.split("=", 1)
        out[k.strip().lower()] = v.strip()
    return out


def resolve_tool_profiles(
    tool_ids: Sequence[str],
    hotkey_overrides: Optional[Dict[str, str]] = None,
    mode_overrides: Optional[Dict[str, str]] = None,
    note_overrides: Optional[Dict[str, str]] = None,
) -> Dict[str, ToolProfile]:
    hk_map = hotkey_overrides or {}
    md_map = mode_overrides or {}
    nt_map = note_overrides or {}
    resolved: Dict[str, ToolProfile] = {}
    for raw_id in tool_ids:
        tid = raw_id.strip().lower()
        base = BUILTIN_TOOL_PROFILES.get(
            tid,
            ToolProfile(
                id=tid,
                display_name=tid,
                hotkey="manual",
                mode="manual",
                process_names=(f"{tid}.exe",),
                network_mode="unknown",
            ),
        )
        hk = hk_map.get(tid, base.hotkey)
        md = md_map.get(tid, base.mode)
        if md not in ("toggle", "hold", "manual"):
            raise ValueError(f"Invalid mode {md!r} for {tid}; use toggle, hold, or manual.")
        if md != "manual":
            parse_hotkey_tokens(hk)  # fail fast on typos
        resolved[tid] = ToolProfile(
            id=base.id,
            display_name=base.display_name,
            hotkey=hk,
            mode=md,
            process_names=base.process_names,
            network_mode=base.network_mode,
            settings_note=nt_map.get(tid, base.settings_note),
        )
    return resolved


def run_preflight(
    playback_name: str,
    capture_name: str,
    tool_ids: Sequence[str],
) -> int:
    print("=" * 76)
    print("  PAIRED BENCHMARK PREFLIGHT CHECK")
    print("=" * 76)
    try:
        from tests.notepad_harness import is_interactive_desktop
        interactive = is_interactive_desktop()
    except Exception:
        interactive = False
    print(f"Interactive input desktop : {'YES (ready for live runs)' if interactive else 'NO (run from unlocked Windows desktop)'}")

    loop = verify_vbcable_loopback(playback_name=playback_name, capture_name=capture_name)
    print(f"Playback endpoint         : {loop['playback_device']} [{loop['playback_hostapi']}]")
    print(f"Capture endpoint          : {loop['capture_device']} [{loop['capture_hostapi']}]")
    print(f"VB-Cable 440Hz loopback   : {'PASS' if loop['passed'] else 'FAIL'} (rms={loop['rms']}, peak={loop['peak']}, sr={loop['sample_rate']})")
    if loop["error"]:
        print(f"  Error                   : {loop['error']}")
    for w in loop["warnings"]:
        print(f"  Warning                 : {w}")

    print("\nDetected tool processes:")
    profiles = resolve_tool_profiles(tool_ids)
    try:
        from engine import __version__ as _repo_ver
    except Exception:
        _repo_ver = None
    for tid, prof in profiles.items():
        snap = sample_tool_processes(prof.process_names, _tool_cmdline_hints(tid))
        state = f"RUNNING ({snap['process_count']} proc, {snap['rss_mb']} MB RSS, ver={snap['detected_version'] or 'unknown'})" if snap["process_count"] else "NOT RUNNING"
        print(f"  - {prof.display_name:<28} [{prof.network_mode:<15}] hotkey={prof.hotkey:<10} mode={prof.mode:<6} -> {state}")
        if tid == "flowpilot" and _repo_ver and snap["detected_version"] and not str(snap["detected_version"]).startswith(_repo_ver):
            print(f"    [WARN] Running FlowPilot is {snap['detected_version']}, while this repo is {_repo_ver}. Restart with v{_repo_ver} before benchmarking!")

    print("\nChecklist before live trials:")
    print("  1. Set each dictation app's microphone to 'CABLE Output (VB-Audio Virtual Cable)'.")
    print("  2. Keep your normal speakers as Windows Default Output (not CABLE Input).")
    print("  3. Verify each app's shortcut matches --hotkey overrides (or use --mode TOOL=manual).")
    print("  4. Run from a normal unlocked Windows PowerShell/Terminal (interactive_desktop=YES).")
    return 0 if loop["passed"] else 1


def run_analyze(ledger_paths: Sequence[Path], out_md: Optional[Path], export_blind_dir: Optional[Path], seed: int) -> int:
    all_trials: List[Dict[str, Any]] = []
    merged_tools: Dict[str, Dict[str, Any]] = {}
    base_meta: Dict[str, Any] = {}
    for idx, p in enumerate(ledger_paths):
        data = json.loads(p.read_text(encoding="utf-8"))
        if idx == 0:
            base_meta = {
                "run_id": "+".join(lp.stem for lp in ledger_paths),
                "timestamp": data.get("timestamp"),
                "manifest": data.get("manifest"),
                "schedule_mode": data.get("schedule_mode"),
                "seed": data.get("seed"),
                "environment": data.get("environment", {}),
                "audio_route": data.get("audio_route", {}),
            }
        merged_tools.update(data.get("tools", {}))
        all_trials.extend(data.get("trials", []))

    summary = summarize_paired_ledger(all_trials, merged_tools)
    combined = {**base_meta, "tools": merged_tools, "trials": all_trials, "summary": summary}
    md = render_markdown_report(combined)
    print(md)
    if out_md:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(md + "\n", encoding="utf-8")
        print(f"Saved Markdown report -> {out_md}")
    if export_blind_dir:
        res = export_blinded_review(
            all_trials,
            export_blind_dir / f"{combined['run_id']}_blinded_review.json",
            export_blind_dir / f"{combined['run_id']}_unblinding_key.json",
            seed=seed,
        )
        print(f"Exported {res['blinded_items']} blinded review items -> {res['review_path']}")
    return 0


def _launch_isolated_flowpilot(
    mode: str,
    capture_device: Dict[str, Any],
    flowpilot_profile: ToolProfile,
    language: str,
    model: str = "base",
    beam_size: int = 1,
) -> Tuple[subprocess.Popen, Path]:
    """Launch an isolated FlowPilot instance pinned to VB-Cable without touching user config."""
    from engine.audio_devices import build_device_selection
    from engine.config import DEFAULT_CONFIG
    from engine.stt_engine import STTEngine

    if not STTEngine.is_model_available(model):
        raise FileNotFoundError(f"Install the local {model} model before benchmarking it")

    exe_path = PROJECT_ROOT / "dist" / "FlowPilot" / "FlowPilot.exe"
    if mode == "exe" or (mode == "auto" and exe_path.is_file()):
        if not exe_path.is_file():
            raise FileNotFoundError(f"Packaged FlowPilot.exe not found at {exe_path}")
        cmd = [str(exe_path)]
    else:
        cmd = [sys.executable, "-X", "utf8", str(PROJECT_ROOT / "desktop_app.py")]

    temp_dir = Path(tempfile.mkdtemp(prefix="flowpilot-paired-bench-"))
    cfg_path = temp_dir / "config.json"
    cfg = dict(DEFAULT_CONFIG)
    cfg.update({
        "audio_input_selection": build_device_selection(int(capture_device["index"])),
        "hotkey": flowpilot_profile.hotkey,
        "hotkey_exclusive": True,
        "hotkey_mode": "push_to_talk" if flowpilot_profile.mode == "hold" else "toggle",
        "language": language,
        "local_model_size": model,
        "beam_size": beam_size,
        "auto_stop_on_silence": False,
        "idle_mic_backoff_sec": 0.0,
        "save_history_text": False,
        "sound_effects_enabled": False,
        "ducking_enabled": False,  # The benchmark feeds recorded speech through a playback device.
        "check_for_updates": False,
        "telemetry_enabled": False,
        "first_run_completed": True,
    })
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    env = os.environ.copy()
    # Parakeet finds its own model; Whisper base still serves other languages and fallbacks.
    env["FLOWPILOT_MODEL_DIR"] = STTEngine.resolve_model_path("base" if model == "parakeet-en" else model)
    env["FLOWPILOT_CONFIG_DIR"] = str(temp_dir)
    env["FLOWPILOT_CONFIG_FILE"] = str(cfg_path)
    env["FLOWPILOT_MUTEX_NAME"] = f"Global\\FlowPilotPairedBench_{os.getpid()}"
    env["FLOWPILOT_PIPE_NAME"] = f"FlowPilotPairedBench_{os.getpid()}"
    env["PYTHONUNBUFFERED"] = "1"
    env.pop("FLOWPILOT_HEADLESS", None)

    with (temp_dir / "runtime.log").open("wb") as log:
        proc = subprocess.Popen(
            cmd,
            cwd=str(PROJECT_ROOT),
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            encoding="utf-8", errors="replace",
        )
    time.sleep(5.0)
    if proc.poll() is not None:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise RuntimeError(f"Isolated FlowPilot exited early with code {proc.returncode}")
    return proc, temp_dir


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Paired VB-Cable Head-to-Head Dictation Benchmark Runner (FlowPilot vs Wispr Flow / Handy / Whisper Flow)."
    )
    parser.add_argument("--tools", nargs="+", default=["flowpilot", "wispr_flow"],
                        help="Tool IDs to compare (builtin: flowpilot, wispr_flow, handy, whisper_flow).")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST,
                        help="Path to a consented real-voice corpus manifest JSON.")
    parser.add_argument("--languages", nargs="+", default=["en"],
                        help="Language codes to include from the manifest (default: en).")
    parser.add_argument("--limit", type=int, default=10,
                        help="Maximum number of clips to run (0 = all matching clips).")
    parser.add_argument("--schedule", choices=("abba", "interleaved", "sequential"), default="abba",
                        help="Paired ordering strategy (default: abba counterbalanced blocks).")
    parser.add_argument("--seed", type=int, default=42, help="Random seed for counterbalancing.")
    parser.add_argument("--hotkey", action="append", default=[],
                        help="Override tool hotkey as TOOL=HOTKEY (e.g. --hotkey wispr_flow=ctrl+win).")
    parser.add_argument("--mode", action="append", default=[],
                        help="Override tool trigger mode as TOOL=toggle|hold|manual.")
    parser.add_argument("--note", action="append", default=[],
                        help="Record tool configuration note as TOOL=TEXT.")
    parser.add_argument("--playback-device", default=DEFAULT_PLAYBACK_NAME,
                        help="Playback device name substring (default: CABLE Input).")
    parser.add_argument("--capture-device", default=DEFAULT_CAPTURE_NAME,
                        help="Capture device name substring (default: CABLE Output).")
    parser.add_argument("--pre-play-delay-ms", type=int, default=250,
                        help="Delay after start trigger before playing WAV (ms).")
    parser.add_argument("--post-play-delay-ms", type=int, default=250,
                        help="Delay after WAV finishes before stop trigger (ms).")
    parser.add_argument("--timeout-sec", type=float, default=12.0,
                        help="Observation deadline after stop trigger (seconds).")
    parser.add_argument("--settle-ms", type=int, default=350,
                        help="No-change stability window before marking visible delivery settled (ms).")
    parser.add_argument("--inter-trial-gap-sec", type=float, default=1.2,
                        help="Pause between consecutive trials (seconds).")
    parser.add_argument("--no-block-prompts", action="store_true",
                        help="Do not pause for ENTER between tool blocks.")
    parser.add_argument("--launch-flowpilot", choices=("none", "auto", "exe", "source"), default="none",
                        help="Launch an isolated FlowPilot instance pinned to the capture device for the run.")
    parser.add_argument("--flowpilot-model", choices=("base", "small", "large-v3-turbo", "parakeet-en"), default="base",
                        help="Installed speech model for the isolated FlowPilot instance "
                             "(large-v3-turbo is accuracy mode and needs an NVIDIA GPU; parakeet-en is "
                             "Parakeet English on transcribe.cpp).")
    parser.add_argument("--flowpilot-beam-size", type=int, choices=(1, 5), default=1,
                        help="Whisper search width for the isolated FlowPilot instance.")
    parser.add_argument("--measure-correction-time", action="store_true",
                        help="Prompt tester to repair imperfect outputs in Notepad and time corrections.")
    parser.add_argument("--tag", default=None, help="Run label for output files.")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "scratch" / "paired_benchmarks",
                        help="Directory for output JSON ledger, Markdown report, and blinded export.")
    parser.add_argument("--export-blind", action="store_true",
                        help="Export blinded review sheet and separate unblinding key.")
    parser.add_argument("--preflight", action="store_true",
                        help="Run VB-Cable loopback + tool process preflight check and exit.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Validate manifest hashes and print randomized paired schedule without executing.")
    parser.add_argument("--analyze", nargs="+", type=Path, default=None,
                        help="Analyze and compare one or more saved JSON ledgers without running live trials.")
    parser.add_argument("--report-out", type=Path, default=None,
                        help="Optional Markdown output path when using --analyze.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    if args.analyze:
        return run_analyze(
            args.analyze,
            out_md=args.report_out,
            export_blind_dir=args.output_dir if args.export_blind else None,
            seed=args.seed,
        )

    if args.preflight:
        return run_preflight(args.playback_device, args.capture_device, args.tools)

    profiles = resolve_tool_profiles(
        args.tools,
        hotkey_overrides=_parse_kv_overrides(args.hotkey),
        mode_overrides=_parse_kv_overrides(args.mode),
        note_overrides=_parse_kv_overrides(args.note),
    )
    limit = None if args.limit <= 0 else args.limit
    fixtures = load_corpus_fixtures(args.manifest, languages=args.languages, limit=limit)
    if not fixtures:
        print(f"[ERROR] No consented WAV fixtures found in {args.manifest} for languages={args.languages}")
        return 2
    fixture_by_id = {f.item_id: f for f in fixtures}
    schedule = build_paired_schedule(
        list(profiles.keys()),
        [f.item_id for f in fixtures],
        schedule_mode=args.schedule,
        seed=args.seed,
    )

    if args.dry_run:
        print(f"Dry run OK: {len(fixtures)} fixtures hashed, {len(schedule)} scheduled trials ({args.schedule}, seed={args.seed}).")
        for s in schedule[:16]:
            fx = fixture_by_id[s.item_id]
            print(f"  #{s.trial_index:03d} blk={s.block_index} tool={s.tool_id:<12} item={s.item_id:<12} dur={fx.duration_sec}s sha256={fx.wav_sha256[:12]}")
        if len(schedule) > 16:
            print(f"  ... ({len(schedule) - 16} more trials)")
        return 0

    from tests.notepad_harness import cleanup_test_fixture, is_interactive_desktop, open_test_notepad
    if not is_interactive_desktop():
        print("[BLOCKED] Current session is NOT attached to the active interactive Windows desktop.")
        print("Run this command from your unlocked Windows desktop PowerShell/Terminal so live hotkeys")
        print("and isolated Notepad focus work identically for FlowPilot and peer apps.")
        return 3

    loop = verify_vbcable_loopback(args.playback_device, args.capture_device)
    if not loop["passed"]:
        print(f"[BLOCKED] VB-Cable loopback preflight failed: {loop['error']}")
        return 4
    playback_dev = find_audio_device_by_name(args.playback_device, "output")
    capture_dev = find_audio_device_by_name(args.capture_device, "input")
    assert playback_dev is not None and capture_dev is not None

    spawned_fp_proc: Optional[subprocess.Popen] = None
    spawned_fp_dir: Optional[Path] = None
    if args.launch_flowpilot != "none" and "flowpilot" in profiles:
        fp_lang = args.languages[0] if len(args.languages) == 1 else "auto"
        print(f"Launching isolated FlowPilot ({args.launch_flowpilot}, lang={fp_lang}, mic={capture_dev['name']})...")
        spawned_fp_proc, spawned_fp_dir = _launch_isolated_flowpilot(
            args.launch_flowpilot, capture_dev, profiles["flowpilot"], fp_lang,
            args.flowpilot_model, args.flowpilot_beam_size,
        )

    run_id = args.tag or f"paired_{'_vs_'.join(profiles.keys())}_{time.strftime('%Y%m%d_%H%M%S')}"
    tool_meta: Dict[str, Dict[str, Any]] = {}
    for tid, prof in profiles.items():
        snap = sample_tool_processes(prof.process_names, _tool_cmdline_hints(tid))
        tool_meta[tid] = {
            **asdict(prof),
            "process_names": list(prof.process_names),
            "detected_version": prof.version_override or snap["detected_version"],
            "initial_process_count": snap["process_count"],
            "initial_rss_mb": snap["rss_mb"],
        }
        if tid == "flowpilot" and spawned_fp_proc is not None:
            tool_meta[tid]["requested_model"] = args.flowpilot_model
            tool_meta[tid]["requested_beam_size"] = args.flowpilot_beam_size

    print("=" * 76)
    print(f"  LIVE PAIRED BENCHMARK  [{run_id}]")
    print(f"  Tools: {', '.join(profiles.keys())} | Clips: {len(fixtures)} | Trials: {len(schedule)} | Mode: {args.schedule}")
    print("=" * 76)

    hwnd, proc, temp_fixture = open_test_notepad()
    driver = HotkeyDriver()
    trials: List[Dict[str, Any]] = []
    last_tool_id: Optional[str] = None
    try:
        for s in schedule:
            if spawned_fp_proc is not None and spawned_fp_proc.poll() is not None:
                raise RuntimeError(f"Isolated FlowPilot exited during the run (code {spawned_fp_proc.returncode})")
            prof = profiles[s.tool_id]
            fx = fixture_by_id[s.item_id]
            if s.tool_id != last_tool_id and not args.no_block_prompts:
                print(f"\n>>> SWITCH / CONFIRM ACTIVE TOOL: {prof.display_name} ({prof.id})")
                print(f"    Hotkey: {prof.hotkey} | Mode: {prof.mode} | Ensure mic = '{loop['capture_device']}'.")
                print("    Ensure peer dictation tools will NOT respond to this hotkey. Press ENTER when ready...")
                input()
                last_tool_id = s.tool_id

            print(f"  [{s.trial_index + 1:02d}/{len(schedule):02d}] {prof.id:<12} | {fx.item_id:<12} ({fx.duration_sec}s)...", end=" ", flush=True)
            row = run_single_live_trial(
                scheduled=s,
                tool=prof,
                fixture=fx,
                hwnd=hwnd,
                playback_device=playback_dev,
                hotkey_driver=driver,
                pre_play_delay_sec=args.pre_play_delay_ms / 1000.0,
                post_play_delay_sec=args.post_play_delay_ms / 1000.0,
                observe_timeout_sec=args.timeout_sec,
                settle_window_sec=args.settle_ms / 1000.0,
                measure_correction_time=args.measure_correction_time,
            )
            trials.append(row)
            print(
                f"{row.get('delivery_status')} | settled={row.get('stop_to_settled_visible_ms')}ms "
                f"| WER={row.get('written_wer')} | facts={row.get('facts_preserved')}"
                + (f" | {row['missing_data_reason']}" if row.get("missing_data_reason") else "")
            )
            if args.inter_trial_gap_sec > 0:
                time.sleep(args.inter_trial_gap_sec)
    finally:
        driver.release_all()
        cleanup_test_fixture(temp_fixture, hwnd=hwnd, process=proc)
        if spawned_fp_proc is not None:
            try:
                spawned_fp_proc.terminate()
                spawned_fp_proc.wait(timeout=5)
            except Exception:
                try:
                    spawned_fp_proc.kill()
                except Exception:
                    pass
        if spawned_fp_dir is not None:
            shutil.rmtree(spawned_fp_dir, ignore_errors=True)

    summary = summarize_paired_ledger(trials, tool_meta)
    ledger = {
        "schema_version": "1.0",
        "run_id": run_id,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "manifest": _safe_relative_path(args.manifest),
        "languages": list(args.languages),
        "schedule_mode": args.schedule,
        "seed": args.seed,
        "timing_config": {
            "pre_play_delay_ms": args.pre_play_delay_ms,
            "post_play_delay_ms": args.post_play_delay_ms,
            "timeout_sec": args.timeout_sec,
            "settle_ms": args.settle_ms,
        },
        "audio_route": {
            "playback_device": loop["playback_device"],
            "playback_hostapi": loop["playback_hostapi"],
            "capture_device": loop["capture_device"],
            "capture_hostapi": loop["capture_hostapi"],
            "preflight_rms": loop["rms"],
            "preflight_peak": loop["peak"],
            "sample_rate": loop["sample_rate"],
        },
        "environment": collect_runtime_environment(PROJECT_ROOT),
        "tools": tool_meta,
        "trials": trials,
        "summary": summary,
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / f"{run_id}.json"
    md_path = args.output_dir / f"{run_id}.md"
    json_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown_report(ledger) + "\n", encoding="utf-8")
    print(f"\nSaved paired ledger  -> {json_path}")
    print(f"Saved paired report  -> {md_path}")
    if args.export_blind:
        blind = export_blinded_review(
            trials,
            args.output_dir / f"{run_id}_blinded_review.json",
            args.output_dir / f"{run_id}_unblinding_key.json",
            seed=args.seed,
        )
        print(f"Saved blinded review -> {blind['review_path']} ({blind['blinded_items']} items)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
