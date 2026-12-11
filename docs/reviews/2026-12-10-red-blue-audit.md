# Red team / blue team audit — 2026-12-10

**Scope.** Branch `feat/v323-runtime-fixes-and-release` after the `master` merge (`78c1d7a`).
Each surface below was attacked with a measurement, not a code reading. A fix was
accepted only if a test fails before it and passes after it, plus a live or corpus
measurement. Alignment target: the outcomes the [competitive scope](../scope/competitive.md)
says a Wispr Flow comparison is judged on — usable text, factual accuracy, time to
correct, delivery, latency, resources — and FlowPilot's own edge, local-only privacy.

## Findings

| # | Surface | Red-team result | Blue-team action | Status |
|---|---|---|---|---|
| 1 | Transcription: streaming prefix checkpoint on a late start | **Confirmed.** When the speaker started ≥ 1 s after recording began, the pause split landed inside the leading silence. Whisper decoded the 0%-voiced prefix as "Okay." / "The", and that word was prepended to the delivered dictation. Seen in 2 of 4 live runs, then reproduced offline deterministically. | A checkpoint now needs ≥ 0.4 s of voiced audio (`MIN_CHECKPOINT_VOICED_SEC`, `STTEngine.voiced_seconds`). Test: `test_checkpoint_never_decodes_leading_silence` (failed before, passes after). | **Fixed** |
| 2 | Transcription: checkpoint finalization at stop time | **Confirmed, larger than #1.** Over 10 EN corpus clips × 3 lead-ins (base model, CPU), checkpoint + tail averaged **20.6% WER**; one full decode averaged **13.8%**. Stop-time cost was the same (702 vs 697 ms p50, 888 vs 857 ms p95), because Whisper encodes a fixed 30 s window either way. The tail is decoded without context and is often breath or room noise, which Whisper turned into phrases ("We could stay down.", "So, how you."). | At stop time FlowPilot does one full decode for any recording that fits one 30 s window. The checkpoint finalizes only longer audio (`should_finalize_with_checkpoint`, `SINGLE_WINDOW_SEC`). Test: `test_short_dictation_finalizes_with_a_full_decode` (failed before, passes after). | **Fixed** for ≤ 30 s; > 30 s path unchanged and **unmeasured** |
| 3 | Local API (`engine/server.py`) | Holds. DNS-rebinding-shaped requests without the token → 401. A wrong token, a bare token, or the token in the query → 401. A foreign origin even with the right token → 403. Path tricks → 404. Traversal and source files through the static mount → 403/404. WebSocket without the token, or from a foreign origin → closed 1008. The token is never served; the web companion asks the user for it. | Locked in: `tests/test_api_attack_surface.py` (17 cases). Mutation check: bypassing the token compare fails 3 cases; bypassing the origin check fails 2. | No defect |
| 4 | Privacy on disk | Holds. Console output carries only character counts. The telemetry log is built from an allowlist with no transcript text, confirmed against the user's real log. History text is off by default. | — | No defect |
| 5 | Model download integrity | Holds. Every model file is SHA-256 pinned, including files on Hugging Face's movable `main` branch, and is deleted on mismatch before use. | — | No defect |
| 6 | Repository privacy | **Confirmed.** The repo is public. The 2026-12-09 phase-1 evidence includes seven full-desktop screenshots showing the operator's terminal and session titles (pushed in `4a02560`). | Both live scripts now take a desktop screenshot only with `--desktop-shot`. The seven pushed screenshots were deleted from the branch on 2026-12-10, but they remain in git history (`4a02560`) unless history is rewritten. | **Removed from tip**; history is the owner's decision |
| 7 | Test harness: Notepad cleanup | **Confirmed, pre-existing.** `cleanup_test_fixture` cannot close Windows 11 tabbed Notepad. Leftover processes reused one window, and a later live run read the wrong tab (false "not delivered"). | Documented in the evidence README. Live-run operators close the leftover processes by PID. | **Open** (harness) |

## Live confirmation of #1 and #2

`scripts/verify_corner_cat_live.py` now also fails if the delivered text contains any
word missing from the clip's reference transcript. The setup is real audio through
VB-Cable, FlowPilot's production recorder, STT and injector, and a real Notepad.

| Runs | Delivered text | Result |
|---|---|---|
| Before (`203217`, `203321`) | "Okay. No one else…", "You can see the No one else could claim that." | 2 of 4 runs prepended unspoken words |
| After (`210922`, `210942`, `211003`) | "No one else could claim that." ×3 | 9/9 checks each, no unspoken words |

Evidence: `docs/testing/theme-overlay-evidence/20261210-2109*-cat-report.json`,
`20261210-211003-cat-report.json`, and their caption frames.

## What this means against Wispr Flow

- **Usable text.** Fixes #1 and #2 remove a whole class of invented words and bring
  short-dictation WER on this corpus from 20.6% to 13.8% (model `base`), at no latency
  cost. A dictation tool that types words nobody said is the failure a Wispr Flow
  user would notice first.
- **Latency.** Stop-time decode is ~0.7 s p50 on this CPU either way. The earlier live
  benchmark measured 770 ms p50 visible latency; that number predates this fix and
  should be re-measured.
- **Accuracy ceiling.** The remaining errors are mostly proper nouns and rare words
  ("Campton Park", "Biter-Elite"). They need a larger model or a personal dictionary,
  not pipeline fixes. Choosing the default model is a product decision with a latency
  cost (`small` ≈ 4.3 s on the older 3.1.1 build).
- **Not established.** No paired Wispr Flow measurement exists yet (the 2026-12-01
  attempt captured room audio on Wispr's side). This audit makes no comparative claim.

## Not covered

Physical microphone; Hindi, Tamil and Malayalam checkpoint behaviour; recordings over
30 s; non-Notepad targets; multi-monitor and DPI; the frozen build (`dist\` predates all
of this).
