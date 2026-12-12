"""Graphics memory (VRAM) used by FlowPilot around one run of the paired benchmark runner.

While ``benchmarks/run_paired_head_to_head.py`` launches the packaged FlowPilot.exe (isolated
from the user's profile) and dictates VB-Cable clips into Notepad, this script samples:

* ``nvidia-smi --query-gpu=memory.used`` for the whole GPU, every 200 ms, and
* FlowPilot's own dedicated GPU memory from the Windows "GPU Process Memory" counter,
  about four times a second (nvidia-smi reports per-process memory as N/A under WDDM).

Phases: ``before`` (15 s, FlowPilot not running), ``launched`` (FlowPilot started, before
the first dictation), ``dictating`` (inside each trial), ``idle`` (between dictations, the
model loaded) and ``after`` (FlowPilot exited). Writes one JSON file with every sample.

Usage:
    python -X utf8 benchmarks/measure_vram.py --model base --limit 5
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import psutil
import win32pdh

ROOT = Path(__file__).resolve().parent.parent
RUNNER = ROOT / "benchmarks" / "run_paired_head_to_head.py"
SAMPLE_MS = 200
BEFORE_SEC = 15.0
AFTER_SEC = 10.0
IDLE_MARGIN_SEC = 1.0
TRIAL_START = re.compile(r"\[(\d+)/(\d+)\]")

Sample = Tuple[float, float]


def flowpilot_dedicated_mb(pid: int) -> Optional[float]:
    """Dedicated GPU memory of one process in MiB, or None when it holds none."""
    try:
        paths = win32pdh.ExpandCounterPath(rf"\GPU Process Memory(pid_{pid}_*)\Dedicated Usage")
    except Exception:
        return None
    query = win32pdh.OpenQuery()
    try:
        handles = [win32pdh.AddCounter(query, p) for p in paths]
        win32pdh.CollectQueryData(query)
        return sum(win32pdh.GetFormattedCounterValue(h, win32pdh.PDH_FMT_LARGE)[1] for h in handles) / 2**20
    finally:
        win32pdh.CloseQuery(query)


class Recorder:
    """Background samplers; every list holds (monotonic seconds, value)."""

    def __init__(self, started_after: float) -> None:
        self.gpu: List[Sample] = []
        self.proc: List[Sample] = []
        self.fp_pid: Optional[int] = None
        self.fp_started: Optional[float] = None
        self.fp_exited: Optional[float] = None
        self._started_after = started_after
        self._stop = threading.Event()
        self._smi = subprocess.Popen(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits", "-lms", str(SAMPLE_MS)],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace")
        self._threads = [threading.Thread(target=self._read_smi, daemon=True),
                         threading.Thread(target=self._watch_flowpilot, daemon=True)]
        for t in self._threads:
            t.start()

    def _read_smi(self) -> None:
        for line in self._smi.stdout:
            if line.strip().isdigit():
                self.gpu.append((time.monotonic(), float(line.strip())))

    def _find_flowpilot(self) -> Optional[int]:
        """Only a FlowPilot.exe started after this script began, never the user's own."""
        for p in psutil.process_iter(["name", "create_time"]):
            if p.info["name"] == "FlowPilot.exe" and (p.info["create_time"] or 0) >= self._started_after:
                return p.pid
        return None

    def _watch_flowpilot(self) -> None:
        while not self._stop.is_set():
            if self.fp_pid is None:
                pid = self._find_flowpilot()
                if pid is not None:
                    self.fp_pid, self.fp_started = pid, time.monotonic()
            elif self.fp_exited is None:
                if not psutil.pid_exists(self.fp_pid):
                    self.fp_exited = time.monotonic()
                else:
                    value = flowpilot_dedicated_mb(self.fp_pid)
                    self.proc.append((time.monotonic(), value or 0.0))
            time.sleep(0.25)

    def stop(self) -> None:
        self._stop.set()
        self._smi.terminate()
        self._smi.wait(timeout=5)
        for t in self._threads:
            t.join(timeout=5)


def run_runner(cmd: List[str]) -> Tuple[int, List[Tuple[float, float]]]:
    """Run the benchmark runner, echo its output, and time each trial from its progress line."""
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, env=env)
    trials: List[Tuple[float, float]] = []
    open_start: Optional[float] = None
    while True:
        chunk = os.read(proc.stdout.fileno(), 4096)
        if not chunk:
            break
        now = time.monotonic()
        text = chunk.decode("utf-8", errors="replace")
        sys.stdout.write(text)
        sys.stdout.flush()
        pos = 0
        while pos < len(text):
            if open_start is None:
                m = TRIAL_START.search(text, pos)
                if not m:
                    break
                open_start, pos = now, m.end()
            else:
                nl = text.find("\n", pos)
                if nl < 0:
                    break
                trials.append((open_start, now))
                open_start, pos = None, nl + 1
    return proc.wait(), trials


def stats(samples: List[Sample], start: float, end: float) -> Dict[str, Optional[float]]:
    values = [v for t, v in samples if start <= t <= end]
    if not values:
        return {"n": 0, "median_mib": None, "max_mib": None}
    return {"n": len(values), "median_mib": round(statistics.median(values), 1), "max_mib": round(max(values), 1)}


def phase_windows(rec: Recorder, t_before: float, t_runner: float, t_end: float,
                  trials: List[Tuple[float, float]]) -> Dict[str, List[Tuple[float, float]]]:
    first = trials[0][0] if trials else t_end
    idle = [(a + IDLE_MARGIN_SEC, b - 0.2) for (_, a), (b, _) in zip(trials, trials[1:]) if b - a > IDLE_MARGIN_SEC + 1.0]
    return {
        "before": [(t_before, t_runner)],
        "launched": [(rec.fp_started or first, first)],
        "dictating": list(trials),
        "idle": idle,
        "after": [(rec.fp_exited or t_end, t_end)],
    }


def summarize(samples: List[Sample], windows: List[Tuple[float, float]]) -> Dict[str, Optional[float]]:
    merged = [s for s in samples if any(a <= s[0] <= b for a, b in windows)]
    return stats(merged, float("-inf"), float("inf"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", required=True, choices=("base", "parakeet-en", "large-v3-turbo"))
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--inter-trial-gap-sec", type=float, default=8.0)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "scratch" / "vram")
    args = parser.parse_args()

    stamp = time.strftime("%Y%m%d-%H%M%S")
    tag = f"vram_{args.model}_{stamp}"
    args.output_dir.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-X", "utf8", str(RUNNER), "--tools", "flowpilot", "--launch-flowpilot", "exe",
           "--flowpilot-model", args.model, "--limit", str(args.limit), "--schedule", "sequential",
           "--inter-trial-gap-sec", str(args.inter_trial_gap_sec), "--no-block-prompts", "--tag", tag,
           "--output-dir", str(args.output_dir)]

    rec = Recorder(started_after=time.time())
    t_before = time.monotonic()
    time.sleep(BEFORE_SEC)
    t_runner = time.monotonic()
    code, trials = run_runner(cmd)
    time.sleep(AFTER_SEC)
    t_end = time.monotonic()
    rec.stop()

    windows = phase_windows(rec, t_before, t_runner, t_end, trials)
    report = {
        "timestamp": stamp, "model": args.model, "runner_exit": code, "runner_command": cmd,
        "flowpilot_exe": str(ROOT / "dist" / "FlowPilot" / "FlowPilot.exe"), "trials": len(trials),
        "phases": {name: {"gpu_memory_used": summarize(rec.gpu, w), "flowpilot_dedicated": summarize(rec.proc, w)}
                   for name, w in windows.items()},
        "runner_ledger": str(args.output_dir / f"{tag}.json"),
        "samples": {"t0": t_before, "gpu_memory_used": rec.gpu, "flowpilot_dedicated": rec.proc,
                    "trials": trials, "flowpilot_started": rec.fp_started, "flowpilot_exited": rec.fp_exited},
    }
    out = args.output_dir / f"{tag}_vram.json"
    out.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(f"\nVRAM ({args.model}), MiB. Whole GPU = nvidia-smi memory.used; FlowPilot = its dedicated usage")
    for name, p in report["phases"].items():
        g, f = p["gpu_memory_used"], p["flowpilot_dedicated"]
        print(f"  {name:<10} whole GPU median {g['median_mib']} max {g['max_mib']} (n={g['n']}) | "
              f"FlowPilot median {f['median_mib']} max {f['max_mib']} (n={f['n']})")
    print(f"Report: {out}")
    return 0 if code == 0 and len(trials) == args.limit else 1


if __name__ == "__main__":
    raise SystemExit(main())
