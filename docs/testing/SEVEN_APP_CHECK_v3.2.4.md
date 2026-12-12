# Seven-app manual check — FlowPilot 3.2.4

Protocol P04 (focus, delivery, clipboard) run by hand on the installed build, one app at a
time, in a disposable document or unsent draft. Terminal input is never executed.

| Field | Value |
|---|---|
| Build | `FlowPilot-Setup-v3.2.4.exe` SHA-256 `A82786E4…`, bundle `FlowPilot.exe` `AA7236C6…`, source `cc72cc9` (installed 2026-12-11) |
| Windows | Windows 11 Home 10.0.26200 |
| Microphone | (recorded at run time) |
| Shortcut | (recorded at run time) |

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

## Results (owner's hand check, not done for 3.2.4; see the [3.2.5 check](SEVEN_APP_CHECK_v3.2.5.md))

| # | App (version) | Trial | Expected | Observed | Right place | HUD status | Clipboard | Notes | Pass |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Notepad | 1–3 | | | | | | | |
| 2 | VS Code | 1–3 | | | | | | | |
| 3 | Chrome (a plain textarea, e.g. a draft) | 1–3 | | | | | | | |
| 4 | Word | 1–3 | | | | | | | |
| 5 | Slack | 1–3 | | | | | | | |
| 6 | Notion | 1–3 | | | | | | | |
| 7 | Windows Terminal (type only, never press Enter) | 1–3 | | | | | | | |

## Scripted run (harness, not the owner's hand check)

Run 2026-12-12 00:47–00:51 with `python -X utf8 scripts/verify_cross_app_delivery.py --only notepad,word,gitbash,conhost-powershell,conhost-cmd,wt-powershell,wt-cmd`.
The harness launches the packaged `dist/FlowPilot/FlowPilot.exe` (every file byte-identical to the installed 3.2.4) with an isolated profile, model `base`, plays two recorded clips into `CABLE Input` per target, and reads each target back. It does not run the three hand-check trials above.

| Target | Clip `en-cv-007` | Clip `en-cv-009` | Notes |
|---|---|---|---|
| Notepad | Pass | Not scored | A Chrome window came to the front during the second trial; FlowPilot's log shows the text went to the test Notepad window. |
| Word | Pass | Pass | |
| Git Bash (mintty) | Pass | Pass | |
| PowerShell (classic console) | **Fail** | **Fail** | Text arrived correctly and the clipboard was restored, but focus was not kept: a FlowPilot window (`Qt6120QWindowIcon`) and, in the second trial, a Windows Terminal window took the foreground. This target has failed in every scripted run since 2026-12-10. |
| cmd (classic console) | Pass | Pass | |
| PowerShell (Windows Terminal) | Pass | Pass | |
| cmd (Windows Terminal) | Not scored | Not scored | A Chrome window came to the front during both trials; where the text went was not recorded. |

Result: 9 of 11 scored trials passed (2 failed, both on the PowerShell classic console); 3 trials were not scored. Every scored delivery had the right words (WER 0) and restored the clipboard.
