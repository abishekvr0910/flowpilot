"""Compare Whisper models and devices through FlowPilot's own STT engine.

Each configuration transcribes the real-voice corpus with the same decoding settings
FlowPilot uses in production (greedy, temperature 0, bounded tokens, prompt budget).
Reported per language: mean WER against the written reference, and per-utterance
decode time (p50/p95) measured after a warm-up decode.

Models are looked up the way FlowPilot looks up optional models: a folder named
``faster-whisper-<name>`` under ``--model-dir`` (or the usual bundled locations).

    python -X utf8 benchmarks/compare_stt_models.py --model-dir S:/ai-models/flowpilot-models \
        --config base:cpu:int8 --config large-v3-turbo:cuda:int8_float16
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

MANIFEST = ROOT / "docs" / "evaluation" / "EN_HI_TA_ML_REAL_VOICE_MANIFEST.json"


def load_audio(path: Path):
    import numpy as np
    import soundfile as sf
    from engine.audio_recorder import resample_audio
    audio, sr = sf.read(str(path), dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != 16000:
        audio = resample_audio(audio, int(sr), 16000)
    return np.ascontiguousarray(audio, dtype=np.float32)


def percentile(values: List[float], q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    k = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[k]


def run_config(spec: str, items: List[dict]) -> Dict:
    from engine.evaluation_metrics import calculate_wer
    from engine.stt_engine import STTEngine

    name, device, compute = (spec.split(":") + ["cpu", "int8"])[:3]
    if not STTEngine.is_model_available(name):
        return {"config": spec, "error": f"model '{name}' not found"}
    engine = STTEngine({"local_model_size": name, "device": device, "compute_type": compute,
                        "beam_size": 1, "use_specialist_asr": False, "cpu_threads": 8})
    import numpy as np
    t0 = time.perf_counter()
    engine.transcribe(np.zeros(16000, dtype=np.float32), language="en")  # load + warm-up
    load_s = time.perf_counter() - t0
    active = getattr(engine, "_active_device", device)

    per_lang: Dict[str, Dict[str, List[float]]] = {}
    rows = []
    for item in items:
        audio = load_audio(MANIFEST.parent / item["audio_file"])
        start = time.perf_counter()
        text = (engine.transcribe(audio, language=item["language"]).get("text") or "").strip()
        ms = (time.perf_counter() - start) * 1000.0
        wer = calculate_wer(item["formatted_reference"], text, item["language"])
        bucket = per_lang.setdefault(item["language"], {"wer": [], "ms": []})
        bucket["wer"].append(wer)
        bucket["ms"].append(ms)
        rows.append({"id": item["item_id"], "lang": item["language"], "wer": round(wer, 4),
                     "ms": round(ms), "text": text})
    try:
        engine.shutdown()
    except Exception:
        pass
    summary = {lang: {"n": len(v["wer"]), "mean_wer": round(statistics.mean(v["wer"]), 4),
                      "p50_ms": round(percentile(v["ms"], 0.5)), "p95_ms": round(percentile(v["ms"], 0.95))}
               for lang, v in per_lang.items()}
    return {"config": spec, "active_device": active, "load_and_warmup_s": round(load_s, 1),
            "summary": summary, "rows": rows}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", action="append", required=True, help="model:device:compute_type")
    parser.add_argument("--languages", default="en,hi,ml")
    parser.add_argument("--model-dir", default="")
    parser.add_argument("--out", type=Path, default=ROOT / "scratch" / "stt_model_comparison.json")
    args = parser.parse_args()
    if args.model_dir:
        os.environ["FLOWPILOT_MODEL_DIR"] = args.model_dir

    langs = {lang.strip() for lang in args.languages.split(",") if lang.strip()}
    items = [i for i in json.loads(MANIFEST.read_text(encoding="utf-8")) if i["language"] in langs]
    results = []
    for spec in args.config:
        res = run_config(spec, items)
        results.append(res)
        if "error" in res:
            print(f"{spec:<40} ERROR {res['error']}")
            continue
        parts = "  ".join(f"{lang}: WER {s['mean_wer']:.3f} p50 {s['p50_ms']}ms p95 {s['p95_ms']}ms"
                          for lang, s in sorted(res["summary"].items()))
        print(f"{spec:<40} [{res['active_device']}] load {res['load_and_warmup_s']}s | {parts}", flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
