# HANDOFF — FlowPilot (`S:\APPs\New folder`)

**Status:** ACTIVE (Hold public distribution per 2026-11-21 directive)  
**Last verified:** 2026-12-10  
**Canonical rules:** [AGENTS.md](AGENTS.md) · Status authority: [docs/STATUS.md](docs/STATUS.md) · Directive: [GEMINI_WINDOWS_DICTATION_DIRECTIVE.md](docs/scope/GEMINI_WINDOWS_DICTATION_DIRECTIVE.md)

## 1. Current Verified State
* **Git & branch:** `feat/v323-runtime-fixes-and-release`, all work committed and pushed (2026-12-10). On top of `a19280f`: `65ca828` signing guards · `2e8236a` resumable Range downloads · `51edded` clipboard read-receipt restore · `1ae738f` developer dictation · `71975e7` Settings/Web Companion/API · `5775029` HUD toast metrics · `ac3a072` STT trailing-word fix (2026-12-04) · `f780df8` paired benchmark runner · `4a02560` theme overlay phases 0–1 · `f0138f6` Corner Cat WIP · then the docs sync. PR #20 (over `master` `4785a88`) now includes this work; head is the latest docs commit.
* **Theme overlay (opt-in, off by default):** Phases 0–2 are done. Verdant Arcana covers phases 0–1. Corner Cat (phase 2) perches beside the companion, sleeps, wakes on speech, and hops once per delivered utterance; the rules are in `ui/perch_behavior.py`, with 22 tests in `tests/test_corner_cat.py`. Live real-audio run 8/8: `docs/testing/theme-overlay-evidence/20261210-203321-*` via `scripts/verify_corner_cat_live.py` (VB-Cable, not a physical mic). Still open for phase 2: a physical-microphone run by the owner and an outsider's 5-minute contributor timing (the implementer's took 7.9 s). Plan and gates: [character platform strategy](docs/scope/FLOWPILOT_CHARACTER_PLATFORM_STRATEGY.md) §10/§12.
* **Red/blue audit (2026-12-10):** [report](docs/reviews/2026-12-10-red-blue-audit.md). Fixed: invented words from silent checkpoint prefixes, and checkpoint finalization for recordings ≤ 30 s (one full decode: 13.8% vs 20.6% WER at the same latency). Live 3/3 exact delivery. Open: the tabbed-Notepad harness leak. The 12-09 desktop screenshots were deleted from the branch but remain in git history (`4a02560`).
* **Worktrees on disk:** `scratch/phase3-worktree` (`fix/packaging-signing-traps`, `52fa53d`, packaging/signing guards already applied in main working tree) and `scratch/trilingual-150-worktree` (`feat/trilingual-150-suite`, `a6f5cb4`).
* **`dist\` is stale with respect to source:** the binaries below and their 79/79 gate predate `ac3a072`, `5775029`, the 12-04 Settings beam selector, and the whole theme overlay. Source audit on 2026-12-09: 81/81.
* **Suites & binaries:** Live interactive `Default`-desktop gate PASSED on the `E05B02C7…` bundle: `tests/run_all_tests.py --require-all` -> **`79 total, 79 passed, 0 skipped, 0 failed`** (`222.03s`, `2026-12-01 00:08:15`, `scratch/v323_interactive_gate_latest.log`). Live VB-Cable + Notepad benchmark (`scratch/paired_benchmarks/v323_vs_wispr_en10.json`, `2026-12-01 00:12:54`): FlowPilot `3.2.3.0` (`offline_local` `base`) achieved **`10/10` (100%) verified first-attempt delivery**, **`10/10` facts preserved**, **`769.85 ms` p50 / `1133.20 ms` p95** visible latency, **`17.82%` mean written WER**, and `384.71 MB` peak RSS (Wispr Flow `1.6.1655.0`'s side captured ambient room Tamil speech instead of `CABLE Output`, invalidating the pairwise delta). `desktop_app.py --self-test` (`0.66s`), `tests/test_standalone_binary_smoke.py` (`104.12 MB` RSS), and `tests/test_release_integrity_fixes.py` passed. Rebuilt unsigned `v3.2.3` artifacts live in `dist\`: `FlowPilot.exe` (`E05B02C7…`, `15.87 MB`), `FlowPilot-v3.2.3-windows-x64.zip` (`1D7E60AE…`), and `FlowPilot-Setup-v3.2.3.exe` (`2DA8A8C5…`, `220.90 MB`); prior builds archived in `scratch\archive_20261130_pre_clipboard_seam_fix\`, `scratch\archive_20261130_pre_upgrade\`, and `scratch\archive_1bd9337\`.
* **Obsolete root handover:** `S:\HANDOVER.md` (and `scratch/patches/HANDOVER.md`) are obsolete—their Tamil ASR patch already landed in `19cb0c1` (`v3.1.1`).

## 2. Locked Decisions & Do-Not-Do Guardrails
* **Hold public distribution** until Slice 1–5 validation, real-app 7-editor matrix, PR approval, and Authenticode signing complete.
* **CI consistency gate:** Always run `scripts/check_repository_consistency.py` after editing any maintained doc (`README.md`, `AGENTS.md`, `docs/STATUS.md`, etc.) and never introduce broken relative links.

## 3. Exact Run & Verify Commands
* **Consistency check (CI-enforced):** `.\.venv\Scripts\python.exe -X utf8 scripts/check_repository_consistency.py`
* **Full 79-suite audit:** `.\.venv\Scripts\python.exe -X utf8 tests/run_all_tests.py` (`--require-all` requires interactive desktop + rebuilt `dist\FlowPilot\FlowPilot.exe`)
* **Build & package:** `.\.venv\Scripts\python.exe -m PyInstaller flowpilot.spec --noconfirm` · `.\.venv\Scripts\python.exe -X utf8 desktop_app.py --self-test`
* **Web companion & Node test:** `npm run start:web` (requires `FLOWPILOT_API_TOKEN` >=32 chars) · `npm test`

## 4. Exact Next Action
* **Release track:**
  1. Confirm CI is green on the pushed head.
  2. Rebuild `dist\` and rerun `tests/run_all_tests.py --require-all` (81 suites) on the Default desktop.
  3. Rerun the Wispr comparison with Wispr's microphone on `CABLE Output` (mute the physical mic): `.\scripts\run_final_desktop_gate_and_benchmark.ps1 -SkipGate -Tag v323_vs_wispr_clean`.
  4. Run the Slice 2 manual 7-app receipts, get PR #20 approval, and Authenticode-sign.
* **Theme track (phase 3 next):**
  1. Owner: one physical-mic dictation with the Corner Cat theme on (tray → ✨ Word Theme → Corner Cat).
  2. One outside developer times the `themes/README.md` five-minute flow.
  3. Then phase 3 or 4 per the strategy doc.
* **Accuracy next:** re-measure visible latency and WER with the paired benchmark on the fixed pipeline, then measure > 30 s dictation and the Hindi, Tamil and Malayalam checkpoint paths.

## 5. Handoff Update Rules (Anti-Collapse)
* Keep [docs/STATUS.md](docs/STATUS.md) and this file synchronized when commits, worktrees, or `dist\` builds change; never duplicate rules from [AGENTS.md](AGENTS.md).
* Re-verify `git status` and `check_repository_consistency.py` before acting if `Last verified` is older than 7 days.
