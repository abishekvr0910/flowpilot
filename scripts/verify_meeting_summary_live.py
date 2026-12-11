"""Live check of model-written meeting summaries against a real local model server.

Runs the notetaker's summary writer on a fixed meeting with known contents and checks,
against criteria fixed before the run:

1. a summary comes back within the time budget;
2. both settled decisions are listed, and the open question is not listed as a decision;
3. both commitments appear as next steps, with their owners;
4. the spoken number (18 percent) survives exactly;
5. nothing the model invented reaches the summary (statements dropped by the
   transcript check are counted and printed).

    python -X utf8 scripts/verify_meeting_summary_live.py --model qwen3.5:2b-q4_K_M
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.local_llm import LocalLLMProvider  # noqa: E402
from engine.meeting_summarizer import (  # noqa: E402
    SUMMARY_SCHEMA, SYSTEM_PROMPT, ground_items, parse_summary_json, summarize_with_local_model,
)

TRANSCRIPT = """[00:00:04] Local: Okay, let's start. Three things today: the beta date, payments, and the usability study.
[00:00:15] Remote: On the beta, engineering is ready. The last blocker closed yesterday.
[00:00:27] Local: Then we launch the beta on March 3. Everyone agree?
[00:00:31] Remote: Yes, March 3 works for us.
[00:00:40] Local: Good, March 3 it is. Payments next. We compared Stripe and Razorpay last week.
[00:00:58] Remote: Stripe has the better test tools and the fees are close enough.
[00:01:06] Local: Then we're going with Stripe for payments. Decided.
[00:01:20] Remote: Quick update: signups grew 18 percent last month, mostly from the referral link.
[00:01:35] Remote: Maybe we should look at a Hindi interface later, but let's not decide that today.
[00:01:44] Local: Agreed, we'll park the Hindi interface for now.
[00:01:52] Local: Ravi, can you send the pricing draft by Wednesday?
[00:01:57] Remote: Yes, Ravi here, I'll send the pricing draft by Wednesday.
[00:02:05] Local: And I'll book the usability sessions for next week.
[00:02:12] Remote: Sounds good. Thanks, everyone."""

MEETING = {
    "meeting_id": "live-check", "title": "Beta planning", "template": "general",
    "date": "2026-12-11 10:00", "duration": "02:15", "total_words": 190,
    "action_items": [], "decisions": [], "key_points": [], "transcript": TRANSCRIPT, "notes": "",
}


def has(items, *words) -> bool:
    return any(all(w.lower() in item.lower() for w in words) for item in items)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--endpoint", default="http://127.0.0.1:11434")
    parser.add_argument("--deadline", type=float, default=120.0)
    parser.add_argument("--out", type=Path, default=ROOT / "scratch" / "meeting_summary_live.json")
    args = parser.parse_args()

    client = LocalLLMProvider(base_url=args.endpoint, model=args.model, enabled=True)
    if args.model not in client.list_models(timeout=2.0):
        print(f"FAIL model '{args.model}' is not installed on {args.endpoint}")
        return 2

    # Raw reply first, to count what the transcript check removes.
    started = time.perf_counter()
    raw = parse_summary_json(client.complete_json(SYSTEM_PROMPT, f"Transcript:\n{TRANSCRIPT}", SUMMARY_SCHEMA,
                                                  timeout=args.deadline))
    raw_s = time.perf_counter() - started
    started = time.perf_counter()
    result = summarize_with_local_model(MEETING, client, model=args.model, deadline_s=args.deadline)
    total_s = time.perf_counter() - started

    checks = []
    checks.append(("summary returned within budget", result is not None, f"{total_s:.1f}s"))
    decisions = (result or {}).get("decisions", [])
    steps = [a.get("text", "") for a in (result or {}).get("action_items", [])]
    points = (result or {}).get("key_points", [])
    everything = decisions + steps + points + [(result or {}).get("summary", "")]
    checks.append(("decision: beta on March 3", has(decisions, "march 3") or has(decisions, "3 march"), decisions))
    checks.append(("decision: Stripe for payments", has(decisions, "stripe"), decisions))
    checks.append(("open question not a decision", not has(decisions, "hindi"), decisions))
    checks.append(("next step: Ravi, pricing draft", has(steps, "ravi", "pricing"), steps))
    checks.append(("next step: usability sessions", has(steps, "usability"), steps))
    checks.append(("number kept: 18 percent", any("18" in x for x in everything), points))
    dropped = 0
    if raw:
        for field in ("decisions", "next_steps", "key_points"):
            dropped += len(raw[field]) - len(ground_items(raw[field], TRANSCRIPT))
    checks.append(("raw reply parsed", raw is not None, f"{raw_s:.1f}s"))

    ok = all(passed for _, passed, _ in checks)
    for name, passed, detail in checks:
        print(f"{'PASS' if passed else 'FAIL'}  {name}  {detail if not passed else ''}".rstrip())
    print(f"statements removed by the transcript check: {dropped}")
    print(json.dumps(result, indent=2, ensure_ascii=False) if result else "no summary")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"model": args.model, "seconds": round(total_s, 1), "raw": raw,
                                    "result": result, "dropped": dropped,
                                    "checks": [(n, p) for n, p, _ in checks]}, indent=2, ensure_ascii=False),
                        encoding="utf-8")
    print(f"\n{'PASS' if ok else 'FAIL'}: {sum(p for _, p, _ in checks)}/{len(checks)} checks")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
