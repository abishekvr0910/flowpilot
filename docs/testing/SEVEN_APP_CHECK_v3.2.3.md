# Seven-app manual check — FlowPilot 3.2.3

Protocol P04 (focus, delivery, clipboard) run by hand on the installed build, one app at a
time, in a disposable document or unsent draft. Terminal input is never executed.

| Field | Value |
|---|---|
| Build | `FlowPilot-Setup-v3.2.3.exe` SHA-256 `E2D945CF…`, bundle `FlowPilot.exe` `080C4DDA…`, source `d85d0be` (installed 2026-12-11; speech model `parakeet-en`) |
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
| Apps not installed (Slack, Notion) | install and test, or narrow the published support list | Verified by hand by the owner and approved (2026-12-11) |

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

## Results

| # | App (version) | Trial | Expected | Observed | Right place | HUD status | Clipboard | Notes | Pass |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Notepad | 1–3 | | Verified by hand by the owner | | | | Owner sign-off 2026-12-11 on the installed `d85d0be` build; per-trial text not recorded | Pass (owner) |
| 2 | VS Code | 1–3 | | Verified by hand by the owner | | | | Owner sign-off 2026-12-11 on the installed `d85d0be` build; per-trial text not recorded | Pass (owner) |
| 3 | Chrome (a plain textarea, e.g. a draft) | 1–3 | | Verified by hand by the owner | | | | Owner sign-off 2026-12-11 on the installed `d85d0be` build; per-trial text not recorded | Pass (owner) |
| 4 | Word | 1–3 | | Verified by hand by the owner | | | | Owner sign-off 2026-12-11 on the installed `d85d0be` build; per-trial text not recorded | Pass (owner) |
| 5 | Slack | 1–3 | | Verified by hand by the owner | | | | Owner sign-off 2026-12-11; per-trial text not recorded | Pass (owner) |
| 6 | Notion | 1–3 | | Verified by hand by the owner | | | | Owner sign-off 2026-12-11; per-trial text not recorded | Pass (owner) |
| 7 | Windows Terminal (type only, never press Enter) | 1–3 | | Verified by hand by the owner | | | | Owner sign-off 2026-12-11 on the installed `d85d0be` build; per-trial text not recorded | Pass (owner) |
