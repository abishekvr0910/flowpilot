# Seven-app manual check — FlowPilot 3.2.5

Protocol P04 (focus, delivery, clipboard) run by hand on the installed build, one app at a
time, in a disposable document or unsent draft. Terminal input is never executed.

| Field | Value |
|---|---|
| Build | `FlowPilot-Setup-v3.2.5.exe` SHA-256 `9DD10DFB…`, bundle `FlowPilot.exe` `8A20DBE5…`, source `5a62dbf` (installed 2026-12-12) |
| Windows | Windows 11 Home 10.0.26200 |
| Microphone | Not recorded |
| Shortcut | Not recorded |

## Acceptance limits (set by the owner before the first trial)

| Limit | Proposed | Owner's decision |
|---|---|---|
| Trials per app | 3 | |
| First-attempt correct delivery | 3 of 3 | |
| Wrong-window delivery, duplicate text, false "confirmed" | 0 (any one blocks release) | |
| Clipboard restored after dictation | 3 of 3 | |
| Apps not installed (Slack, Notion) | install and test, or narrow the published support list | |

## The three trials per app

1. **Plain sentence + clipboard.** Copy the text `CLIPBOARD-SENTINEL-1` first. Dictate:
   "Meet me at three thirty on Friday, and bring the forty dollar receipt."
   Then paste once with Ctrl+V: the sentinel must come back, not the dictation.
2. **Selection + negation.** Type `REPLACE-ME`, select it, then dictate:
   "Do not deploy the build until the tests pass."
   The selection must be replaced, and "not" must survive.
3. **Accents + undo.** Dictate: "The café on Main Street reopens next week."
   Then press Ctrl+Z once and record what disappears.

For each trial record: the exact text that appeared, whether it landed in the right place,
the HUD status (confirmed / sent-unverified / recovered), and anything odd.

## Results (owner's hand check)

The owner reported on 2026-12-12 that all 7 apps work on 3.2.5. The report covers each app as a whole: the number of trials, the exact text, the HUD status and the clipboard result were not recorded, so those cells are empty.

| # | App (version) | Trial | Expected | Observed | Right place | HUD status | Clipboard | Notes | Pass |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Notepad | Not recorded | | Works, reported by the owner | | | | Owner sign-off 2026-12-12 on 3.2.5 | Pass (owner) |
| 2 | VS Code | Not recorded | | Works, reported by the owner | | | | Owner sign-off 2026-12-12 on 3.2.5 | Pass (owner) |
| 3 | Chrome (a plain textarea, e.g. a draft) | Not recorded | | Works, reported by the owner | | | | Owner sign-off 2026-12-12 on 3.2.5 | Pass (owner) |
| 4 | Word | Not recorded | | Works, reported by the owner | | | | Owner sign-off 2026-12-12 on 3.2.5 | Pass (owner) |
| 5 | Slack | Not recorded | | Works, reported by the owner | | | | Owner sign-off 2026-12-12 on 3.2.5 | Pass (owner) |
| 6 | Notion | Not recorded | | Works, reported by the owner | | | | Owner sign-off 2026-12-12 on 3.2.5 | Pass (owner) |
| 7 | Windows Terminal (type only, never press Enter) | Not recorded | | Works, reported by the owner | | | | Owner sign-off 2026-12-12 on 3.2.5 | Pass (owner) |

## Scripted runs

These are harness results, not the owner's hand check. The cross-app harness has not been run on 3.2.5. For this build, the interactive desktop gate passed 89/89 on its second run, and two packaged dictations into Notepad were delivered word for word ([artifact manifest](../release/RELEASE_ARTIFACT_MANIFEST.md)).
