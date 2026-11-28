# FlowPilot v3.2.3: whole-product testing scope for Gemini

Date: 2026-11-16

Owner: release lead; execution: Gemini, maintainers, and consenting testers

Purpose: discover product and release problems before a controlled pilot and public release. This is a test plan, not evidence that a feature passed.

## Instructions to Gemini

1. Read [current status](../STATUS.md), the [release scope](release.md), [pilot checklist](../pilot/PILOT_TESTING_CHECKLIST.md), [privacy policy](../../PRIVACY.md), and the current source and UI. Reconcile discrepancies against the actual build. Inventory every visible page, setting, command, and enabled integration; map each to a test ID below or add an explicit untested item to the results. Historical feature names and this plan do not prove availability.
2. Preserve the existing checkout, release artifacts, user settings, and personal data. Do not modify product code, publish, push, merge, sign, install certificates, contact testers, or distribute binaries without the owner's authorization. Prepare a reviewable invitation and test packet for approval; do not send it.
3. Work in an isolated profile and use disposable test documents, accounts, clipboard content, and synthetic speech. Obtain tester consent before recording or collecting data. Never request passwords, API tokens, personal transcripts, or sensitive screenshots. Keep raw recordings and transcripts local by default; share only consented, sanitized evidence.
4. Record results against exact source commit and artifact hashes. Never turn a skip, a mock, a source-only check, a tester report, or unverified paste into an independently verified pass. Do not claim all configurations or features work from a single machine. Do not promise competitive superiority without paired measurements.
5. Write a coverage ledger with IDs, actual feature and access path, expected behavior derived from source, test method, owner, results, evidence, and gaps. Status values: NOT RUN, PASS, FAIL, BLOCKED, SKIPPED, NOT APPLICABLE. An unavailable optional feature is not an automatic pass; explain why it is unavailable. Record whether evidence is automated, directly observed, or tester-reported.

## Candidate and constraints

The recorded candidate is source `1bd9337`, with documentation-only head `2f5872a`; confirm both before testing. The unsigned executable recorded in the manifest has SHA-256 `1492C507B0E3BF1E23ED6C3FB1A4C1DF0F198BBA2771BC87E45B2CD2FD9BC663`. Confirm the archive and installer against the current [artifact manifest](../release/RELEASE_ARTIFACT_MANIFEST.md); do not rely on this text for future builds. The packaging fixes on `fix/packaging-signing-traps` are separate from this candidate. Signing changes bytes: record and test the final signed executable, installer, archive, and hashes separately.

The recorded 74/74 interactive suite on `1bd9337` and isolated microphone trials are historical evidence, not substitutes for tester coverage. The seven-app matrix was reported by the owner; obtain per-app receipts or label its details unverified. The packaged-GUI cold-start check, independent PR review, and release signing remain open unless independently rechecked and documented.

## Test participants and environments

Recruit a small, consented pilot that includes developers and general writers, multiple Windows 10/11 machines where available, fresh and upgrade profiles, built-in and USB microphones, CPU and available GPU configurations, and multiple accents/languages represented by willing participants. Record actual coverage and gaps; do not assume access to all devices or paid applications. Run each critical scenario on at least two independent machines if available and mark gaps otherwise. Test accessibility needs with participants who volunteer them; do not infer accessibility compliance from a checklist.

For every session record: date, tester pseudonym and consent, artifact source and SHA-256, installer or portable build, Windows version, app and version, device/driver and audio API, model/language, GPU/CPU, profile type, hotkey mode, network state, and whether the desktop was unlocked and interactive. Never include credentials or private paths in shared reports.

## Critical pilot checks

| ID | Area | Tasks and expected evidence |
|---|---|---|
| P01 | Install and first run | Verify hash and disclose unsigned status; test portable setup and installer only when explicitly authorized. Check launch, onboarding, permissions, model setup, tray/exit, clean uninstall and user-data behavior. Record upgrade and rollback limits without deleting a real profile. |
| P02 | Core dictation | Test toggle and push-to-talk, short and long utterances, pauses, silence, cancel, repeated starts/stops, startup and shutdown. Record missing/duplicated words, first-attempt success, recovery, and state feedback. |
| P03 | Idle mic and hardware | After 65–70 seconds idle in the packaged GUI, focus Notepad, trigger the real hotkey and speak immediately; compare opening words with a known phrase and verify visible output. Repeat on available hardware; record cold-open delay, missed onset, device selection, unplug/reconnect, permissions denied, busy or missing mic, and recovery. Do not infer device release from stale ConsentStore data. |
| P04 | Focus, delivery, clipboard | Test Notepad, VS Code, Chrome, Word, Slack, Notion, and Windows Terminal where available. For each use a disposable document: plain text, Unicode, punctuation, multiline, cursor position, focus changes, selection behavior, application undo, clipboard preservation including non-text formats, and failed/elevated targets. Verify actual destination contents; distinguish CONFIRMED, sent-unverified, failed and recovered. Avoid executing dictated terminal commands. |
| P05 | Hotkeys and lifecycle | Test shortcut conflicts, held keys and repeats, rapid press/release, rebind, restart, focus changes, suspend/resume, exit during capture, and invalid shortcuts. Confirm other apps retain rejected shortcuts and no keys get stuck. |
| P06 | Factual integrity | Use known phrases containing numbers, dates, currency, negation, names, paths, URLs, identifiers and punctuation. Compare raw recognition and formatted output; flag dropped or changed facts, hallucinations, and silence-induced text. |
| P07 | Developer dictation | In developer, technical and terminal styles test identifiers, camel/snake case, paths and the spoken operators `->`, `=>`, `:=`, `::`, `===`, `!=`, `??`, `&&`, `||`. Include ordinary speech such as “press the right arrow key” and separate negations. Check insertion order and review text before any command execution. |
| P08 | Recovery and safe editing | Force a delivery failure, inspect recovery text, copy/paste it once, and verify no duplicate or misleading success. Confirm external Replace and Revert remain unavailable; verify preview and Copy Output and scratchpad transactions separately. |
| P09 | Privacy and offline | With models already provisioned, disconnect network and verify dictation, startup, and expected model-missing behavior; separately instrument outbound connections where feasible. Check fresh-profile history-off defaults, saved-profile preferences, local history deletion, scratchpad and meeting storage, clipboard behavior and explicit model download consent. State observation limits. |
| P10 | Packaging and release | Check clean and existing profiles, installer/portable smoke and offline self-test, notices, rollback and downgrade limits. For final signed artifacts verify both executable signatures, timestamps, ZIP integrity and embedded executable, installer contents, hashes and post-signing smoke. Keep unsigned pilot evidence separate from signed release evidence. |

For each application in P04 record individual trial counts and separate confirmed, unverified, failed, recovered, duplicated, and wrong-target outcomes. Do not aggregate them into a single success percentage that hides an application failure.

## Full feature inventory and optional checks

Gemini must first verify whether each feature is exposed in the exact candidate; test actual behavior and leave unavailable combinations open or not applicable with a reason.

| ID | Feature family | Coverage to assign and record |
|---|---|---|
| F01 | Settings and UI | Every visible page, control, defaults, validation, persistence, keyboard navigation, accessibility labels, scaling, multi-monitor behavior, tray, HUD non-activation, errors and restart. |
| F02 | Speech models and language | Explicit provisioning, missing/corrupt models, base/small and optional Tamil specialist when available, CPU fallback and real GPU if available, language selection/quick switch, multilingual and code-switching. Measure recognition using consented real speech; synthetic speech is supplementary. |
| F03 | Writing intelligence | Styles, punctuation, spoken commands and corrections, FactGuard, literal-speech collisions, profile precedence and safe fallback. Check negatives as well as happy paths. |
| F04 | Personalization | Dictionary, aliases, snippets, literal safety, add/edit/delete, persistence, conflicts, import/export if exposed, history-off behavior and restart. |
| F05 | Scratchpad, transforms, history | Scratchpad save/restore and transactional undo; preview and copy; external rewrite refusal; history opt-in, deletion, retention and upgrade. |
| F06 | Meeting, insights, dashboard | Availability, recording permissions/consent, start/stop/cancel, saved data, summaries and limitations, deletion, empty/error states, local storage and resource usage. Do not use a real meeting without participant consent. |
| F07 | Companions | Selection, visibility policies, focus preservation, settings persistence, creator and asset handling where exposed; media/full-screen and multi-monitor behavior. |
| F08 | Local API and web companion | In a disposable local environment verify loopback binding, no-token/invalid-token refusal, authorized requests, WebSocket origin/token handling, audio limits and errors, startup/shutdown, and client compatibility. Never expose test credentials or bind to a public interface. |
| F09 | Scripts and integrations | Inventory existing hooks and coding-tool integration separately from proposed work. For enabled local hooks use only harmless test scripts in an isolated profile; check opt-in, ordering, failure/time limits, permissions and whether outputs can alter facts. Do not claim VS Code, Codex or Claude Code integrations exist without source and actual workflow evidence. |
| F10 | Experimental features | Local text repair, transliteration, translation, and other exposed experiments: verify opt-in/default state, model and network requirements, factual safety, failure behavior, storage and clear labeling. Mark unsupported or unconfigured cases honestly. |
| F11 | Audio behavior | Device identity, input level, VAD and silence stop settings, ducking and restoration after cancellation/crash, pre-roll, sample-rate fallback, unplug/replug and recovery. Record observed host APIs and hardware. |
| F12 | Security and trust | Review local API boundaries, logs, update behavior, dependencies, bundled notices and exposed settings. Existing CI includes Bandit and pip-audit; a separate authorized Strix trial may supplement them but cannot substitute for Windows testing. Do not scan live systems or send source to a hosted model without explicit approval. |

## Automated and interactive gates

Run on the exact candidate in the appropriate environment, recording command, commit, artifact identity, logs, exit code, suite totals, skips, failures, and reason. Do not run interactive tests on a locked or non-input desktop.

```powershell
.\.venv\Scripts\python.exe -X utf8 scripts/check_repository_consistency.py
.\.venv\Scripts\python.exe -X utf8 tests/test_stt.py
.\.venv\Scripts\python.exe -X utf8 tests/run_all_tests.py --require-all
npm test
```

Also verify current hosted CI on the intended PR head, build provenance and PR approval independently. A strict release gate with skipped suites fails; hosted CI and source tests do not prove final signed-binary behavior. Label any tests using an earlier binary or mocked injection accordingly. The existing release scope remains authoritative for mandatory promotion requirements.

## Pilot packet for human testers

Prepare a short, plain-language packet containing candidate identity and checksum, signing status, installation and removal instructions, isolated test profile instructions, hotkey and recovery steps, P02–P08 tasks, optional tasks selected for each tester, how to stop and report a problem, consent and data-handling terms, and a feedback form. Do not distribute an unsigned candidate until the owner explicitly approves a controlled pilot and its disclosure. For a public release, complete signing and verify the final bytes first.

Tester feedback should capture task ID, expected versus observed behavior, steps, frequency and impact, environment, and consented redacted evidence. Include free-text questions: what was confusing, what required correction, and whether they would use it in real work. No real private data or credentials are required.

## Measurement and decision

Define thresholds with the release owner before collecting pilot results; do not invent pass rates after seeing data. Record per-app first-attempt delivery, verified versus unverified outcomes, onset clipping, transcription/fact errors, correction time, cold/warm latency and failure recovery with denominators and device conditions. Measure visible delivery only with a verified observer; otherwise label it unmeasured. For a competitive comparison use identical consented recordings, hardware, applications, speakers and scoring across products, and report limitations and costs.

Triage failures as release-blocking, pilot-blocking, or follow-up with owner, reproduction, evidence, affected artifact, fix and retest. Block release on unresolved critical delivery, data loss, privacy or security defects, failed mandatory gates, or missing approval/signature. A feature marked unavailable must not be advertised as complete. End with a coverage table, open risks, tester feedback, exact artifacts, and a clear recommendation: fix, continue pilot, or request release approval.
