# FlowPilot project status

## Delta Update (Verified 2026-12-12, 3.2.5)

- **v3.2.5 replaces 3.2.4 as the download** (built at `5a62dbf`, Setup `9DD10DFB…`). The interactive
  `--require-all` gate passed 89/89 on its second run; the first had 2 failures while the PC ran at about half
  speed. Details and hashes are in the [artifact manifest](release/RELEASE_ARTIFACT_MANIFEST.md). Still unsigned.
- **Upgrades remove old program files** (PR #24). Checked on a real install: nothing left over, user folder unchanged.
- **FFmpeg, x264, x265 and the ASIO libraries are out of the package** (PR #25): the ZIP went from 306 to 278 MB.
- **Graphics memory measured** (PR #23): [report](evaluation/VRAM_3.2.4_2026-12-12.md).

## Delta Update (Verified 2026-12-11, 3.2.4)

- **v3.2.4 replaces 3.2.3 as the download** (PR #22, built at `cc72cc9`, Setup `A82786E4…`). With that build
  the interactive `--require-all` gate passed 89/89 (205.82 s), and a silent upgrade from 3.2.3 kept the settings.
  Hashes are in the [artifact manifest](release/RELEASE_ARTIFACT_MANIFEST.md). Still unsigned.
- **v3.2.3** was published earlier the same day (PR #20 merged as `0310d9b`) from the `d85d0be` build (Setup `E2D945CF…`).
- **First-run review of that release** found problems a new user meets at once: the wizard's microphone
  test failed on 48 kHz-only microphones, two wizard boxes were empty, the Insights cards were
  unreadable, and tables had near-white text on white. Fixed in source with rendering tests for both
  themes (`tests/test_ui_polish.py`); 3.2.4 ships the fixes.
- **The English model is offered during setup** where a graphics chip makes it fast. A real 731 MB
  download started in the wizard finished after setup closed and switched the model on by itself.
- **The CI failure on `6b26a32` was a real bug:** an edited transform script kept running its old version
  when two saves shared a timestamp. It is reloaded by content now.

## Delta Update (Verified 2026-12-11, Parakeet English and Handy equivalence)

- **New English model `parakeet-en`** (`8e3528d`): the Parakeet Unified EN 0.6B file Handy uses,
  run through transcribe.cpp 0.6.0 on Vulkan. It decodes while you speak. Chosen in Settings;
  the 731 MB model downloads from a pinned revision and is checked by SHA-256. Whisper still
  handles other languages, translation and fallbacks.
- **Every model:** the 150 ms post-roll is skipped when speech had already stopped
  (stop-to-capture about 20 ms instead of about 165 ms).
- **Packaged build vs Handy** (`36e2b05`, 20 held-out FLEURS clips): delivered 20/20 vs 20/20;
  stop-to-text p50 139/194 ms vs 269/273 ms; WER 6.71/5.44% vs 6.26/4.29% (per clip 4–4, 12 ties);
  memory 372–421 MB (one process) vs 696 MB (Handy with its WebView2 processes). Equivalent
  accuracy, lower latency on these clips; not shown more accurate.
  [Report](evaluation/OPEN_SOURCE_COMPARISON_2026-12-11.md).
- **First dictation of a new build took 6.8 s** while the GPU driver compiled pipelines;
  `d85d0be` warms the model up at load instead.
- **Fixed:** Settings opened a configured `small` model as `tiny` and saved it that way.
- **Measurement fix:** the paired runner now counts each app's whole process tree; the earlier
  Handy memory figure (230 MB) left out its WebView2 processes.
- **Unexplained:** in the first live Parakeet run the app captured audio and then delivered
  nothing, with no error. Not seen in the 45 FlowPilot trials since.
- **Gate and install:** the full desktop gate passed at `d85d0be` (88/88, 204 s). Its installer
  step was first stopped by low system memory and then rebuilt; `d85d0be` is installed (Setup
  `E2D945CF…`, exe `080C4DDA…`). Live check with these bytes: 3/3 delivered, 98–227 ms. The
  owner's config uses `parakeet-en`; the installed app loads it on Vulkan at 352 MB working set.
- **7-app check:** the owner checked all seven apps by hand on the installed build and signed
  them off (per-trial text not recorded): [ledger](testing/SEVEN_APP_CHECK_v3.2.3.md).
- **Wispr Flow head-to-head still not run:** two more 2-clip probes typed room speech instead of
  the test clips. Wispr's saved microphone (written during the last probe) is still the
  Plantronics headset, not `CABLE Output`.

## Delta Update (Verified 2026-12-11, cross-app fixes and open-source comparison)

- **Fixed: dictation lost in Word and Notepad when FlowPilot brought them forward.** The
  foreground bypass tapped Alt on its own, which opened Word's ribbon shortcuts and Notepad's
  menu, so the paste went into the ribbon. A mask key between Alt down and up fixes it
  (`a2e7196`). Cross-app check from source: Notepad, Word and Git Bash 6/6.
- **Cross-app harness:** it now finds only the current run's windows; a leftover Git Bash window
  from an earlier run had been receiving the input (`1223b5d`).
- **Compared with Handy v0.10.3** (the most-used open-source offline dictation app) on 20 held-out
  FLEURS clips: [report](evaluation/OPEN_SOURCE_COMPARISON_2026-12-11.md).
  - **Delivery:** 20/20 for both.
  - **Accuracy:** FlowPilot's accuracy mode ties Handy (per-clip 4–4, 12 ties). The default
    (Whisper base) is behind, at about 10.3% vs 5.0% WER.
  - **Latency:** Handy is faster, about 250 ms vs about 525 ms (default) and about 900 ms
    (accuracy mode).
  - **Memory (corrected later the same day):** 230 MB was `handy.exe` alone. Counted with its
    WebView2 processes, Handy uses 696 MB against FlowPilot's 845 MB in Whisper GPU mode.
- **Fixed during the comparison:** a prompt-glossary echo in accuracy mode (`ce28489`), and
  capitalization after list markers (`d574bd5`). A latency change made things worse and was
  reverted (`53ca3f6` → `e6215ba`): pre-decodes keep a laptop GPU out of its idle clock state.
- **Build `e6215ba`:** exe `7DA2A8C0…`, Setup `2E1D73AB…`; self-test passed. The desktop gate run
  was stopped at suite 6 of 86 by low system memory (5 passed, none failed). It is not installed;
  the installed build is still `672266b`.
- **Wispr Flow head-to-head not run:** Wispr's saved microphone is still the headset, and a probe
  showed it transcribing room audio, not the test clip.

## Delta Update (Verified 2026-12-11, accuracy mode and local summaries)

- **GPU accuracy mode (opt-in):** `large-v3-turbo` on an NVIDIA GPU. Real-voice corpus,
  RTX 3050 4 GB, `int8_float16` (`benchmarks/compare_stt_models.py`):

  | Model, device | EN WER | HI WER | p50 per utterance |
  | --- | --- | --- | --- |
  | base, CPU int8 (default) | 13.6% | 108% | 1,097 ms |
  | small, CPU int8 | 11.0% | 81% | 3,162 ms |
  | large-v3-turbo, CPU int8 | 8.0% | 40% | 12,394 ms |
  | large-v3-turbo, GPU int8_float16 | 8.0% | 44% | 443 ms |

  Without a usable GPU, turbo falls back to base, because on the CPU it is too slow for
  dictation. Malayalam is 100% WER for every Whisper size. Explicit `"device": "cuda"` used to
  skip loading the CUDA runtime, so every decode fell back to the CPU; that is fixed.
- **Meeting summaries by a local model (opt-in):** loopback Ollama, LM Studio or llama.cpp.
  Statements the transcript does not support are dropped, and any failure keeps the built-in
  summary. Live check with qwen3.5 2B on the GPU passed 8/8 criteria in 2.8 s; a two-part
  meeting passed 3/3 runs at about 8 s.
- **Cross-app harness:** it now never presses keys into another app. A trial where someone else's
  window takes the foreground is reported as "desktop in use" and not scored.
- **Slack and Notion:** verified by hand by the owner (ledger updated).

## Delta Update (Verified 2026-12-10, rebuild and install)

- **Rebuilt from `af0c040`:** `FlowPilot.exe` `CA5B4FD6…`, ZIP `7F3DFB0C…`, Setup `9483454C…`
  (unsigned pilot). Hashes are in the [release manifest](release/RELEASE_ARTIFACT_MANIFEST.md).
- **Desktop gate `--require-all`: 83/83** on the rerun. The first run was 81/83: two Notepad
  delivery suites reported `SENT_UNVERIFIED` while the desktop was in use, and both passed
  on their own.
- **Installed** over v3.1.1 on the release laptop. The installed exe matches the build.
- **Tooling fix:** `scripts/package_installer.py` used to compile the installer even when given
  `--help`; it now parses its arguments first.
- **Code signing prepared:** [runbook](release/CODE_SIGNING.md) and
  `scripts/signing_preflight.py`. `signtool` is present; a certificate is the only missing
  piece.
- **Open:** the [7-app manual check](testing/SEVEN_APP_CHECK_v3.2.3.md), the paired Wispr
  Flow run, signing, and PR approval.

## Delta Update (Verified 2026-12-10, red/blue audit)

Full report: [2026-12-10 red/blue audit](reviews/2026-12-10-red-blue-audit.md).

- **Fixed: invented words in dictation.** The streaming prefix checkpoint could split
  inside leading silence. Whisper decoded the silence as "Okay." / "The" and prepended
  it. Checkpoints now need ≥ 0.4 s of voiced audio.
- **Fixed: checkpoint finalization accuracy.** On 10 EN clips × 3 lead-ins (base,
  CPU), checkpoint + tail averaged 20.6% WER against 13.8% for one full decode, at
  the same stop-time cost (702 vs 697 ms p50). Recordings that fit one 30 s Whisper
  window now finalize with a full decode. Recordings over 30 s are unchanged and
  unmeasured.
- **Live confirmation:** before the fix, 2 of 4 real-audio runs delivered unspoken
  words. After it, 3 of 3 delivered exactly "No one else could claim that.", with 9/9
  checks each.
- **Held under attack:** the local API (new `tests/test_api_attack_surface.py`, 17
  cases, mutation-checked), on-disk privacy, and model hash pinning.
- **Open:** the tabbed-Notepad harness leak. The 2026-12-09 full-desktop screenshots
  were deleted from the branch, but they remain in git history (`4a02560`).

## Delta Update (Verified 2026-12-10, Corner Cat)

- **Overlay phase 2 is finished.** Corner Cat is registered (`BUILTIN_CHARACTERS`) and ships as
  `themes/corner-cat`. It perches beside the companion. The sleep, wake and single-hop
  rules live in pure-Python `ui/perch_behavior.py`: the cat wakes on speech-level audio
  and hops once per delivered final for the current session in which speech was heard.
  It never hops on silence, mic-open, cancel, error or blocked password fields, stale
  sessions, repeated finals, or recovery replays. `desktop_app` feeds it only engine
  payloads (`audio_level`, session start/end, the final). All characters now paint
  through `ui/theme_characters.py`.
- **Tests:** new `tests/test_corner_cat.py` (22). A deliberately broken version of each
  hop guard fails at least one test.
- **Live run (real audio, not a physical mic):** `scripts/verify_corner_cat_live.py`
  passed 8/8 (`docs/testing/theme-overlay-evidence/20261210-203321-*`). A recorded clip
  played through VB-Cable into FlowPilot's production recorder, STT and injector. The
  cat perched asleep, woke during speech, hopped exactly once, and returned to its
  perch. A silent session never hopped. Notepad kept the foreground, and no FlowPilot
  window ever took it.
- **Contributor test:** 7.9 s from copying `_template` to a rendered pack, but run by
  the implementer. An outsider's timing is still open, and so is a physical-microphone
  run.
- **Open finding (STT, not the overlay):** in 2 of 4 live runs Whisper prepended words
  that aren't in the audio ("Okay.", "You can see the"). The cable is silent at idle.
  Cause not established; see the evidence README.

## Delta Update (Verified 2026-12-10)

- **Everything is committed now.** `feat/v323-runtime-fixes-and-release` advanced from `a19280f`
  by 11 commits: 10 grouped code commits (`65ca828`..`f0138f6`) plus one docs commit (`c1b76a3`). Commits: signing guards, resumable
  downloads, clipboard read receipt, developer dictation, Settings/Web Companion/API,
  HUD toast metrics, STT trailing-word fix, paired benchmark runner, theme overlay
  phases 0–1 (`4a02560`), Corner Cat WIP (`f0138f6`). Pushed 2026-12-10, so PR #20 now includes
  `c1b76a3`.
- **Theme overlay.** Phases 0–1 landed in `4a02560`, which in its own worktree passed theme packs,
  theme overlay, desktop app, and network egress (4/4). Phase 2 continued in `f0138f6` and was finished
  in `79d70d2`.
- **`dist\` predates this work.** The `E05B02C7…` bundle (2026-11-30) and its 79/79
  interactive gate don't include the 2026-12-04 STT/Settings/HUD changes or the theme
  overlay. A rebuild plus `--require-all` is needed before any release claim covers them.
- **`scratch/accuracy-dec04/` doesn't measure 3.2.3.** Its reports name FlowPilot `3.1.1.0`, an installed older build.
  `base` delivered 2/10 (96% WER), so treat that run as broken. Don't cite either run for 3.2.3.

## Delta Update (Verified 2026-12-09)

- **Shareable theme overlay, Phase 0–1 shipped.** New `engine/speech_events.py` (frozen
  `SpeechEvent` + `final_event_from_state`), `engine/theme_loader.py` (bundled
  `<repo>/themes` + `~/.flowpilot/themes`, installed-overrides-bundled, data-only packs),
  `ui/theme_renderer.py` (bounded word-by-word reveal), `ui/theme_overlay.py` (separate
  `WS_EX_NOACTIVATE` caption window), tray `✨ Word Theme` menu, and `overlay_theme`
  config default `"none"` (opt-in). Ships `themes/verdant-arcana` (original Verdigris
  character) and `themes/_template`. Dictation path untouched: the overlay only replays
  text the engine already delivered.
- **Live Windows evidence** ([`docs/testing/theme-overlay-evidence`](testing/theme-overlay-evidence/README.md),
  run `20261209-222330`): 8/8 checks observed with a real Notepad target — plain insertion
  `CONFIRMED_INSERTED` before any theme; the delivered utterance revealed 0→2→4→6→9 words
  between 47 ms and 532 ms (766 ms frame complete, 1200 ms upper bound); foreground window
  never left Notepad across 79 samples; overlay is a distinct HWND that never became
  foreground; a malformed pack was skipped while Verdant Arcana kept rendering; a pack
  dropped into the user themes folder was discovered and rendered without restart.
- **Suites:** `tests/test_theme_packs.py` (17) and `tests/test_theme_overlay.py` (13)
  added to `tests/run_all_tests.py`. Full audit: `81 total, 81 passed, 0 skipped,
  0 failed` (323.67 s). After the final renderer pass (graded bloom, Verdigris
  geometry) and the tray action-rebuild fix, the two theme suites,
  `tests/test_desktop_app.py`, and `tests/test_network_egress.py` were re-run and
  passed; the remaining suites do not import these modules. One precedence bug
  (installed did not override bundled) and one empty-text completion bug were caught
  by the new suites and fixed.
- **Known caveat, unrelated to this feature:** quitting `FlowPilotApp` before
  `app.exec()` faults at process exit in this environment (access violation, reproduced
  on unmodified `desktop_app.py` from HEAD); the in-loop quit path used by
  `tests/test_desktop_app.py` exits 0. `scripts/verify_theme_overlay_live.py` therefore
  tears down from inside the event loop.

## Delta Update (Verified 2026-12-01)

- **Git & worktrees:** Local branch `feat/v323-runtime-fixes-and-release` (`3.2.3`) sits at `a19280f` (2026-11-28, 1 commit ahead of PR #20 `2f5872a` over `master` `4785a88`), plus uncommitted release-readiness upgrades: paired head-to-head benchmark (`benchmarks/run_paired_head_to_head.py`, `benchmarks/delivery_observer.py`, `tests/test_paired_head_to_head.py`), merged packaging signing guards (`52fa53d` in `scripts/package_windows_release.py` and `scripts/package_installer.py`), resumable HTTP `Range` downloads (`engine/model_downloader.py`), delayed-render clipboard read-receipt restore with `_safe_clipboard_copy_is_default()` mock-seam guard (`engine/clipboard_snapshot.py`, `engine/text_injector.py`, `tests/test_clipboard_restore.py`), single-runner mutex guard in `scripts/run_final_desktop_gate_and_benchmark.ps1`, Settings/Web Companion/API alignment (`ui/settings_dialog.py`, `ui/index.html`, `ui/app.js`, `engine/server.py`), and Developer dictation intelligence (`pascal case`, `dash dash` flags, and active-window `snake_case`/`UPPER_SNAKE_CASE` symbol restoration in `engine/writing_intelligence.py`). Active worktrees live at `scratch/phase3-worktree` (`fix/packaging-signing-traps`, `52fa53d`) and `scratch/trilingual-150-worktree` (`feat/trilingual-150-suite`, `a6f5cb4`).
- **Rebuilt v3.2.3 artifacts (2026-11-30, unsigned):** Rebuilt `dist/FlowPilot/FlowPilot.exe` (`E05B02C7…`, `15.87 MB`), `dist/FlowPilot-v3.2.3-windows-x64.zip` (`1D7E60AE…`, `550` members, `94` notices, CRC passed), and `dist/FlowPilot-Setup-v3.2.3.exe` (`2DA8A8C5…`, `220.90 MB`) from the updated `3.2.3` tree (prior builds archived in `scratch/archive_20261130_pre_clipboard_seam_fix/`, `scratch/archive_20261130_pre_upgrade/`, and `scratch/archive_1bd9337/`). See [artifact manifest](release/RELEASE_ARTIFACT_MANIFEST.md).
- **Verification on rebuilt tree:** Live interactive `Default`-desktop gate PASSED on the `E05B02C7…` bundle: `tests/run_all_tests.py --require-all` -> **`79 total, 79 passed, 0 skipped, 0 failed`** (`222.03s`, `2026-12-01 00:08:15`, `scratch/v323_interactive_gate_latest.log`). Live VB-Cable + Notepad benchmark (`scratch/paired_benchmarks/v323_vs_wispr_en10.json`, `2026-12-01 00:12:54`): FlowPilot `3.2.3.0` (`offline_local` `base`) achieved **`10/10` (100%) verified first-attempt delivery**, **`10/10` facts preserved**, **`769.85 ms` p50 / `1133.20 ms` p95** visible latency, **`17.82%` mean written WER**, and `384.71 MB` peak RSS; Wispr Flow `1.6.1655.0`'s side (`6/10` delivered) captured ambient room Tamil speech instead of `CABLE Output`, invalidating the pairwise delta until re-run on `CABLE Output`. `scripts/check_repository_consistency.py` (`79` suites, `0` errors), `desktop_app.py --self-test` (`0.66s`), `tests/test_standalone_binary_smoke.py` (`104.12 MB` RSS), and `tests/test_release_integrity_fixes.py` passed. Earlier post-upgrade offline benchmark on the same writing/audio engine is recorded in [COMPETITIVE_BENCHMARK_v3.2.3-final.json](evaluation/COMPETITIVE_BENCHMARK_v3.2.3-final.json) (`11.92%` onset WER, `+14.06%` 48kHz penalty, `18.47%` Tamil CV WER / `3.97%` CER, `18.0%` Polish CV WER, `100.0%` context/self-correction pass rate / `0.0%` formatted WER, `736.98 ms` P50 / `750.99 ms` P95 post-stop).
- **Distribution:** the 2026-11-21 hold ended when the owner published v3.2.3 on 2026-12-11. The notes below describe earlier builds.

---

Reviewed 2026-11-14. This is the current status entry point. Dated specifications,
pilot receipts and audits retain historical context;
their completion labels do not establish the state of newer source or binaries.

## Source, downloads, and verification

| Item | Observed state |
| --- | --- |
| Baseline `master` | `4785a8862eedd3b9ef67fe341baab30925c86b12` (PR #19 merged cleanup, version `3.2.2` before `3.2.3` bump) |
| Post-merge `master` desktop gate | `73 total, 73 passed, 0 skipped, 0 failed` (`342.01s`, `--require-all`, `interactive_desktop: true`) on `4785a88` ([post-merge evidence](reviews/evidence/2026-11-14-postmerge-desktop-gate.json)) |
| Latest published application download | [v3.2.5](https://github.com/abishekvr0910/flowpilot/releases/tag/v3.2.5), published 2026-12-12, unsigned installer and ZIP |
| 3.2.0 / 3.2.1 / 3.2.2 artifacts | Local build records in the manifest; no corresponding published GitHub release found on the review date |
| Candidate branch on 2026-11-15 | `feat/v323-runtime-fixes-and-release` (`3.2.3` source); unsigned Windows x64 pilot build rebuilt from `1bd9337` (PR #20 review fixes) on 2026-11-15, and the interactive `--require-all` gate passed on that commit with the rebuilt bundle (`74/74` — [evidence](reviews/evidence/2026-11-15-v323-1bd9337-desktop-gate.json)); hosted CI run `43720284097` succeeded on the same commit; requires the manual application matrix, PR approval, and signing before public release |
| Handy reference | Source at `aca8985190c3ad7f361d8a80cb30f179513ed690` (v0.10.1); [comparison and sources](research/HANDY_SOURCE_REVIEW_2026-11-14.md) |

The [artifact manifest](release/RELEASE_ARTIFACT_MANIFEST.md) preserves older build
hashes. This cleanup does not revalidate those bytes or promote a release.

## Where the product stands

| Area | Implementation and remaining evidence |
| --- | --- |
| Windows dictation | Local capture, VAD, Whisper, formatting, and delivery exist. `device="auto"` probes `cublas64_12.dll` and `cublasLt64_12.dll` (`_has_cuda_runtime_libs`, including `CUDA_PATH\bin`, `nvidia/*/bin`, and `PATH` lookup) before CTranslate2 load, plus retains lazy CPU fallback. `Win32HotkeyService` wires `WH_KEYBOARD_LL` hook suppression for `registered` hotkeys only, serializes press/release callbacks via `_SerialCallbackDispatcher` (with shutdown invalidation and overlap-free `stop()`/`reset()`), and applies `0.3s` `WM_HOTKEY` debounce; `WritingIntelligence` adds spoken developer operators with scoped `FactGuard` parity (`not equals->!=`). |
| Text delivery and recovery | Focus checks, status distinctions, terminal protections, and recovery exist. Broad first-attempt reliability across real editors still requires an interactive matrix. |
| External text editing | Transform preview and Copy Output work. External rewrite and undo are disabled because a window handle and a copied selection do not verify the document revision or current range. Scratchpad transactions remain separate. |
| Microphone identity | Persistent identity, missing-device refusal, and `idle_mic_backoff_sec` (`60.0` default) standby WASAPI stream release exist (serialized against start/config/stop transitions via `_mic_release_lock` and generation tokens; `FlowOrchestrator.stop()` drains hotkey dispatch before closing capture and guards post-shutdown mic startup). Releasing an idle stream clears its pre-roll buffer and trades away pre-roll after inactivity until the next cold open (`0` disables backoff; cold-start delay and onset loss remain unmeasured on hardware matrices). Dated 3.5mm and USB bus receipts cover specific hardware, not all devices. |
| Languages and models | Whisper and a Tamil ONNX specialist exist, with explicit model provisioning and bounded benchmark reports. Diverse speakers and code switching need further evaluation. |
| Local text repair | Implemented, experimental, disabled by default. Its presence in master supersedes the old claim that it exists only on a sandbox branch. |
| Privacy | Offline model use, history off for new profiles, loopback integrations, and clipboard exclusion requests exist. User scripts, destination apps, clipboard readers, and separately configured model services have separate boundaries. |
| Distribution | Installer and signing tools exist. Published v3.1.3 binaries are unsigned. Tools for signing are not evidence of signed downloads. |
| Companion, meeting, and workspace tools | Implemented features have tests, but broad implementation is not proof of usability or production quality. Core dictation remains the priority. |

## Inconsistencies addressed by this cleanup

- Platform support is explicit: Windows 10/11 x64 releases, experimental macOS/Linux
  source adapters, and no iOS/iPadOS or Android app. Package classifiers advertise
  only the supported Windows target and are checked in CI.
- README defaults now match configuration: manual stop by default, 2.5-second
  optional silence timeout, automatic device selection, and current recovery keys.
- Node metadata agrees with Python, installer, and PE version metadata.
- Test counts come from the runner instead of conflicting copied counts. Strict
  release checks also recognize unittest and pytest skips, including stderr.
- Source version, local build records, and published downloads are distinguished.
- Old scope and handoff documents are labelled historical and point here.
- Unsafe selection rewrite/undo dispatch and its fabricated confirmed status are
  removed. Ctrl+Alt+T consistently opens preview.
- Windows clipboard exclusion uses the documented format names and pywin32 handle
  handling. A request failure is reported by the helper rather than called success.
- CUDA failure during lazy decoding retries the same recording once on CPU;
  subsequent calls reuse CPU, and logs report the actual loaded device.
- Smart Pause now uses pycaw's shipped interfaces for capture endpoints, cancels
  a recording through the complete discard lifecycle, and stops its sampler on shutdown.
- CI checks metadata agreement, documented defaults, suite registration, and links
  in maintained entry documents with `scripts/check_repository_consistency.py`.

## Verification of v3.2.3 candidate and earlier baselines

Prior to `3.2.3` edits, merged `master` commit `4785a8862eedd3b9ef67fe341baab30925c86b12` passed all **73** registered suites with `--require-all` on an interactive desktop (`342.01s`, [post-merge evidence](reviews/evidence/2026-11-14-postmerge-desktop-gate.json)), while the pre-merge PR #19 cleanup baseline is recorded in [2026-11-14-repository-cleanup.json](reviews/evidence/2026-11-14-repository-cleanup.json).

On `feat/v323-runtime-fixes-and-release` (`3.2.3`), `tests/run_all_tests.py` executed **74** registered suites after the clean PyInstaller rebuild and packaging (`166.72s`) with **69 passed, 5 skipped, 0 failed** (`PASSED WITH SKIPPED SUITES`, [2026-11-14-v323-audit.json](reviews/evidence/2026-11-14-v323-audit.json)):

- **Interactive desktop skip blocker:** This command session ran on the isolated Windows desktop `exebox-27ZH55UNHJBDIBCO3FOALXVLJR` (`OpenInputDesktop` resolves to `Default`), so `tests/notepad_harness.py:is_interactive_desktop()` returned `False`. The five live desktop/UIA suites skipped: `Text Injection & Clipboard Safety`, `End-to-End 5-Cycle Notepad Dictation`, `Cross-Application Injection & Focus`, `18-Scenario Full Specification End-to-End`, and `Modern UI Automation & Focus Robustness`.
- **Additional post-build checks passed:** `desktop_app.py --self-test` loaded `CPU (int8, threads=8)` directly without CUDA retry error and transcribed `'FlowPilot offline dictation verified.'` in `0.71s`; `npm test` (`flowpilot@3.2.3`) passed REST/WebSocket integration checks.
- **Signing status:** No `signtool.exe` or Authenticode certificate is present on this build host; `dist/FlowPilot/FlowPilot.exe` (`3.2.3.0`) and `dist/FlowPilot-Setup-v3.2.3.exe` (`3.2.3`) report `NotSigned` (`UNSIGNED_PILOT`).

On 2026-11-15, the interactive `Default`-desktop `--require-all` gate ran on the branch
(`.venv` interpreter, packaged `FlowPilot.exe` `e57508a2…` present) and passed
**74 total, 74 passed, 0 skipped, 0 failed** (`256.06s`,
[2026-11-15-v323-branch-desktop-gate.json](reviews/evidence/2026-11-15-v323-branch-desktop-gate.json)).
Two findings from that session, both fixed or explained in the evidence file:

- `tests/test_stt.py` had silently depended on the user-profile HuggingFace hub cache
  (`~/.cache/huggingface/hub/models--Systran--faster-whisper-base`), a path the engine never
  reads. Host disk cleanup removed that cache and the suite failed while dictation itself kept
  working from the bundled `models/faster-whisper-base`. The weights check now uses
  `STTEngine.resolve_model_path("base")` and asserts a `.bin` weight file in the resolved
  directory, so it measures the path the engine actually loads.
- One gate attempt failed `End-to-End 5-Cycle Notepad Dictation` because the Windows Search
  flyout (`Windows.UI.Core.CoreWindow`) held foreground while the harness waited for Notepad
  document focus. The suite passed standalone and in the recorded contiguous re-run; live
  desktop suites remain sensitive to concurrent user input during the gate.

After the PR #20 review fixes landed as `1bd9337`, the bundle, portable ZIP, and installer
were rebuilt from that commit (clean working tree) and the same gate was re-run on it with
the rebuilt `FlowPilot.exe` `1492c507…` present: **74 total, 74 passed, 0 skipped, 0 failed**
(`248.91s`,
[2026-11-15-v323-1bd9337-desktop-gate.json](reviews/evidence/2026-11-15-v323-1bd9337-desktop-gate.json)).
The rebuilt binaries remain `NotSigned`; hashes are in the
[artifact manifest](release/RELEASE_ARTIFACT_MANIFEST.md). The manual application matrix was
not part of this run.

## Next work, in order

1. Done 2026-12-12: the manual 7-app check on 3.2.5 passed (owner sign-off, [ledger](testing/SEVEN_APP_CHECK_v3.2.5.md)).
2. Run a valid Wispr Flow head-to-head: Wispr's own microphone setting must be `CABLE Output`, confirmed in its config and by a 2-clip probe ([procedure](testing/WISPR_FLOW_HEAD_TO_HEAD.md)). Until then nothing can be said about FlowPilot against Wispr.
3. Close the out-of-the-box gap with Handy: the bundled default (Whisper base) is less accurate and slower than Handy; `parakeet-en` matches it but is a separate 731 MB download.
4. Expand consented speech evaluation across speakers, languages, spontaneous speech and noise. Report model, host, corpus, errors, fact preservation and correction time separately; take latency claims to 100+ paired trials.
5. Implement external editing only with verified document revision, selection/range, and post-edit checks. Do not re-enable it by accepting a caller-supplied label.
6. Get an Authenticode certificate and sign `FlowPilot.exe` and the installer in the next release. Signing changes the bytes, so record new SHA-256 checksums.

Historical branches and releases were inspected, not deleted. The absence of a
current file does not prove sensitive material was erased from Git history. No
history rewrite, branch deletion, or release replacement is part of this cleanup.
