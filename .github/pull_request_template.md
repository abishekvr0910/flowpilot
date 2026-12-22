## Summary

<!-- Briefly describe what changed and why. -->

Closes #

## Type of Change

- [ ] Bug fix (non-breaking change fixing an issue)
- [ ] Feature (non-breaking change adding functionality)
- [ ] Documentation / release hygiene
- [ ] Tests / CI
- [ ] Refactor / chore

## Architecture & Safety Invariants

Check all invariants verified for this change (see [CONTRIBUTING.md](../CONTRIBUTING.md)):

- [ ] **Zero cloud egress:** Audio capture, transcription, and formatting remain 100% on-device (`127.0.0.1` loopback only); no implicit model downloads or remote telemetry added.
- [ ] **Truthful status:** `InjectionStatus` never reports `CONFIRMED` without physical buffer verification (`WM_GETTEXT` / UI Automation).
- [ ] **Focus & clipboard safety:** Floating HUD keeps `WS_EX_NOACTIVATE` / `Qt.WindowDoesNotAcceptFocus`; clipboard snapshot/restoration rules remain intact (or N/A).
- [ ] **FactGuard preservation:** Numbers, currency, dates, technical tokens, and negations are preserved without silent alteration (or N/A).
- [ ] **Subprocess & UTF-8 safety:** Any new/edited `subprocess` call passes `encoding="utf-8", errors="replace"` and child Python processes run with `-X utf8` (or N/A).

## Verification

Record what you actually ran (do not claim untested paths as verified):

- [ ] `python -X utf8 scripts/check_repository_consistency.py`
- [ ] `python -X utf8 tests/run_all_tests.py` (state pass count / any skipped hardware checks)
- [ ] `npm test` (if REST/WebSocket API or web companion was touched)
- [ ] `python -X utf8 tests/test_standalone_binary_smoke.py` (if packaging or PyInstaller spec was touched)
- [ ] Interactive Windows check (microphone / target editor / tray) — *optional for docs-only PRs; note tested apps or mark "Not run"*

### Notes / Observed Output

<!-- Paste concise command results or manual verification observations here. -->

## Public PR Privacy Check

- [ ] I confirmed this PR contains no real audio, personal transcripts, clipboard contents, signing certificates/passwords (`FLOWPILOT_SIGN_*`), API tokens, or `.flowpilot/` profile files.
