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
| `20261209-222330-contributor-mint-ink.png` | A pack dropped into the user themes folder, rendered without restart |
| `20261209-222330-report.json` | Machine-readable copy of every check and frame |

The run's full-desktop screenshots were removed on 2026-12-10: they showed the operator's
terminal and session titles, and this repository is public. The focus result rests on the
79 `GetForegroundWindow()` samples in check 5, not on a picture.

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

---

# Corner Cat live evidence (phase 2) — 2026-12-10

Produced by `python -X utf8 scripts/verify_corner_cat_live.py`. This used **real audio
through the production pipeline**: a recorded English clip
(`private/corpus/en/en-cv-007.wav`, "No one else could claim that.") played into
`CABLE Input`. FlowPilot's own recorder captured it from `CABLE Output`, local Whisper
`base` transcribed it, the injector pasted it into a dedicated Notepad document, and
the overlay reacted only to the engine's state payloads. The one thing **not**
exercised is a physical microphone. Exit code `0`, `8/8 checks OBSERVED, 0 failed`
(run `20261210-203321`).

| File | What it shows |
|---|---|
| `20261210-203321-cat-perch-asleep.png` | Theme on, before any speech: cat perched beside the companion, eyes closed, sleep dots |
| `20261210-203321-cat-awake.png` | During playback: eyes open, ears up (awake in 108/142 samples while the clip played) |
| `20261210-203321-cat-caption-hop.png` | Delivered utterance revealing, cat mid-hop with spark |
| `20261210-203321-cat-perch-after.png` | After hold + fade: back on the perch, asleep |
| `20261210-203321-cat-report.json` | Every check with its measured detail |

Full-desktop screenshots aren't kept for these runs. They capture the operator's whole
desktop (file names, other windows), and this repository is public. The script saves
one only with `--desktop-shot`.

Checks:

1. **Perch asleep once the theme is on.** `corner-cat` was active, the window was 72x72
   beside the visible HUD, and the cat was asleep.
2. **Wakes on speech.** Awake in 108 of 142 samples during playback, asleep before it.
3. **Utterance reaches Notepad.** State sequence `starting → listening →
   partial_transcript → stopping → processing → validating → formatting → pasted`.
   The clip's words were in the read-back buffer.
4. **Exactly one hop.** One `on_final` call, granted, for the run's session id. The
   repeated `partial_transcript` events did not hop.
5. **Back on the perch** after the hold and fade.
6. **Silent dictation never hops.** A second session with nothing playing went
   `starting → listening → stopping → processing → idle`: no final, no hop, no text
   added, never awake.
7. **No FlowPilot window takes the foreground.** 611 samples. The overlay HWND never
   appeared, and no window owned by the test process did.
8. **Notepad holds the foreground** for the whole run. The only transition was the
   initial focus on Notepad.

Contributor test, timed and **run by the implementer, not an outsider**: following
`themes/README.md` literally, I copied `_template`, changed `id`, `name` and colours, and
added `"character": {"renderer": "corner-cat"}`. Discovery, selection, perch and
render took **7.9 s**, with no loader issues. An outside developer's timing is still
open.

`_superseded/` keeps three earlier cat runs:

- `202910`, 6/7: the focus check failed when the operator's Windows Terminal window took
  the foreground. That isn't FlowPilot; the script now separates its own windows from
  other processes.
- `203055`, 8/8: run before the final caption-centring and hop-start fixes.
- `203217`, 7/8: "utterance reaches Notepad" failed. The engine reported `pasted`, but
  the read-back tab didn't hold the text. This is the tabbed-Notepad harness caveat
  above: four leftover test Notepad processes from earlier runs were reusing one window.
  It passed once those were closed.

**Finding outside the overlay — fixed the same day** (see [the red/blue audit](../../reviews/2026-12-10-red-blue-audit.md); runs `210922`, `210942` and `211003` delivered the exact clip text 3/3). In two of the four live runs, Whisper put words
in front of the clip's words that the clip doesn't contain: run `203217` delivered
"Okay. No one else…" and run `203321` delivered "You can see the No one else could
claim that.". The caption frames show this, and the overlay only replays delivered
text. Over a 5 s capture the cable was silent at idle (RMS 0.00000), and Windows
doesn't route system audio to it. The cause is not established. Both affected runs
emitted a `partial_transcript` checkpoint, but so did a clean run (`203055`). This is
a dictation-accuracy issue in the existing STT path, not in the theme overlay.
