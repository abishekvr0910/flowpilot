# Theme overlay live evidence — 2026-12-09

Produced by `python -X utf8 scripts/verify_theme_overlay_live.py` on a real Windows
desktop with real Notepad, not a mock. Exit code `0`, `8/8 checks OBSERVED, 0 failed`.

| File | What it shows |
|---|---|
| `20261209-222330-reveal-0047ms.png` | Overlay painted, 0 of 9 words revealed (panel + Verdigris only) |
| `20261209-222330-reveal-0141ms.png` | 2 words: "arcane words" |
| `20261209-222330-reveal-0250ms.png` | 4 words: "...emerge in" |
| `20261209-222330-reveal-0375ms.png` | 6 words |
| `20261209-222330-reveal-0532ms.png` | all 9 words, second line wrapping ("glass") |
| `20261209-222330-reveal-0766ms.png` | finished reveal, held |
| `20261209-222330-desktop.png` | Full screen: Notepad still focused and receiving text, overlay above the companion HUD |
| `20261209-222330-contributor-mint-ink.png` | A pack dropped into the user themes folder, rendered without restart |
| `20261209-222330-report.json` | Machine-readable copy of every check and frame |

## Checks and how they were measured

1. **Plain insertion before any theme** — `TextInjector.inject_with_status` into the test
   Notepad; status `CONFIRMED_INSERTED` and the phrase present in the read-back buffer.
2. **Theme discovery + selection** — `FlowPilotApp._on_theme_selected("verdant-arcana")`;
   catalog contains the bundled pack.
3. **Overlay shown for the delivered utterance** — fed the engine's real `SUCCESS`
   payload; overlay visible at ~0 ms, `526x87`.
4. **Word-by-word reveal** — frames grabbed from the live widget at 47/141/250/375/532/766 ms:
   visible words `0 → 2 → 4 → 6 → 9 → 9`; opaque text pixels
   `1984 → 3294 → 3831 → 5107 → 6295 → 6295`.
5. **Focus never stolen** — `GetForegroundWindow()` sampled 79 times during the reveal:
   one distinct value, the Notepad HWND. No activation call anywhere in the overlay.
6. **Distinct HWND** — overlay `16976708` vs Notepad `11404896`; the overlay HWND never
   appears in the foreground samples.
7. **Malformed pack rejected** — `theme.json` truncated to invalid JSON in the user
   themes folder; active theme stayed Verdant Arcana, status line reports
   `1 pack(s) skipped`, no overlay blanking.
8. **Drop-in pack without restart** — `themes/_template` copied into the user folder,
   rediscovered, selected and rendered in the same process.

Renderer cost, measured separately with a 50-word utterance (`RevealText.draw` into a
premultiplied `QImage`): 2.5 ms/frame mid-reveal and 5.1 ms/frame once settled, after
limiting the three-pass bloom to words that are still emerging. The first measurement of
the all-passes version was 22.2 ms/frame settled, which is why the bloom is graded.

`_superseded/` holds earlier runs of the same script: the first used a pixel metric that
counted the panel (so the reveal was not measurable), the second was interrupted mid-run,
and later ones predate the bloom grading, the final Verdigris geometry, or a stale
Notepad tab that put an unrelated file-not-found dialog in the screenshot. They are kept
only so nobody mistakes them for current evidence.

## Full audit

`python -X utf8 tests/run_all_tests.py` → `Suites: 81 total, 81 passed, 0 skipped,
0 failed` (323.67 s) with both new suites registered. The final renderer pass (graded
bloom, final Verdigris geometry) and the tray action-rebuild fix came after that run; the
two theme suites, `test_desktop_app.py`, and `test_network_egress.py` were re-run on the
final code and passed. All other suites are independent of these modules.

## Not covered here

- A physical microphone dictation with the overlay enabled was not run end to end; the
  overlay was driven by the exact `SUCCESS` payload the orchestrator emits, and plain
  insertion was proven separately in check 1.
- Multi-monitor, non-100% DPI, and non-Notepad targets were not measured.
- The frozen build was not rebuilt in this run; `flowpilot.spec` now ships `themes/` and
  `tests/test_theme_packs.py` covers the `sys._MEIPASS/themes` lookup.
- Harness caveat, pre-existing and not part of this feature: Windows 11's tabbed Notepad
  cannot be closed by `cleanup_test_fixture` (it only closes the classic single-document
  `Edit` host), so a test tab can stay open with its fixture file already deleted and
  raise a file-not-found dialog on the next launch. The leftover test-only Notepad
  processes were closed by hand after this run; no user Notepad window was touched.
