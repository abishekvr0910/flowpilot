# FlowPilot handoff: a shareable Windows dictation overlay

**Owner:** The implementation agent owns discovery, implementation, the developer example, and the Windows acceptance run. **Decision:** Build one opt-in demo on the existing desktop app. Consider a wider product pivot after people use it and an outside developer makes a theme. This document commissions the work. Live results are pending.

> **Read first:** [Character platform strategy](FLOWPILOT_CHARACTER_PLATFORM_STRATEGY.md) records the market position and two constraints that change this brief. (1) The HUD paints no speech text today and `partial_transcript` only fires after ≥2.8 s of audio, roughly every 1.6 s, so the first demo should **reveal the finalized utterance word by word**, not stream live partials. (2) No franchise character may ship in the repo, the release archive, or the launch clip; an original design in the same visual register is required.

## Who this is for and what is missing

The first user is a Windows creator who wants to record a 15-second vertical clip of their voice becoming usable text in an ordinary app. The second is a developer who sees the clip, clones the repo, and wants their own character on screen that afternoon. FlowPilot already dictates, draws pets, and accepts custom companion assets. The missing experience is a single drop-in folder that couples the appearance of spoken words and a character's reactions, and a real demonstration that the words reach the editor while the effect plays.

The simplest design worth trying is one existing HUD, one small declarative manifest per theme, a handful of reusable drawing effects, and one **Reload themes** action in the existing UI. Speech recognition and insertion continue through FlowPilot's existing path. The current local recognizer is the starting choice because it already supplies speech events. Reconsider a provider only if measurements show recognition is the bottleneck. A cloud experiment would need an explicit user choice and accurate disclosure of where audio goes. It is unnecessary for the first overlay.

## Start from the working tree

The inspected checkout was `feat/v323-runtime-fixes-and-release` at `a19280f`, with staged and unstaged work including the HUD, injection, settings, tests and packaging. Recheck status and file diffs on arrival, coordinate overlapping edits, and preserve the current working changes. Follow the root and component AGENTS files.

| Follow this path | Reuse |
|---|---|
| `engine/orchestrator.py` → `desktop_app.py:StateBridge` | Speech activity, optional session-scoped `partial_transcript` with `text`, and the finalized utterance. Inspect the event payloads in the actual checkout. |
| `ui/floating_hud.py`, `ui/companion_visibility_controller.py` | Existing paint loop, non-activating Windows flags, corner positioning, hidden/quiet modes and reduced-motion behavior. The controller owns visibility. |
| `engine/companion_assets.py`, `ui/companion_renderer.py`, `ui/pet_sprites.py`, Companion Studio | Existing sprite sheets, state frames and cat artwork. Keep existing user-created companions readable. |
| `flowpilot.spec`, `tests/notepad_harness.py`, `benchmarks/delivery_observer.py` | Bundled assets, a dedicated Notepad document, and observation of actual delivered text. Inspect any mocks before deciding what a test proves. |

## Build in four increments

1. **Plain overlay first.** On an interactive Windows desktop, establish that a spoken phrase reaches a fresh Notepad document with the overlay off. Record the phrase and time from hotkey release to visible text. Then paint the same phrase in the existing HUD using the existing Qt bridge. The renderer observes events. It must never insert text, launch a second recognizer, acquire focus, or delay delivery to finish an animation. Handle a partial as a revisable preview for the current session. Replace it with the final wording once. If partials are unavailable, animate the real final words as they arrive. Distinguish that behavior in the demo notes.
2. **Make the folder the extension API.** Discover `themes/<id>/theme.json` in the source checkout. Bundle the starters in the Windows build and support adding a folder in a writable per-user `themes/` directory on installed builds. Show the effective folder through **Open themes folder**. One reload repopulates the existing selector and applies changes without restarting or editing a registry file. Validate before swapping the active theme. A malformed pack gets a readable error and the previous working theme still renders. Define a deterministic duplicate-ID rule. Load bounded local PNG assets confined to their pack and cache decoded frames outside the paint loop. Use data-only packs so reviewing a community theme does not require executing contributor code.
3. **Ship all three looks through the same parser.** No branch in core may depend on a starter ID. **Doctor Doom:** words emerge with a readable green arcane glow and a short energy pulse. **Spider-Man:** red/blue text with a brief web strand or web accent on emergence. **Reactive Corner Cat:** a small sleeping cat wakes on actual speech activity and jumps once on genuine utterance completion, then settles. Silence, opening the microphone, cancelled dictation, repeated partials and stale session events must not trigger a completion jump. One completed spoken sentence per hotkey cycle is sufficient for v1. Keep overlay text suppressed for sensitive targets; if sensitivity cannot be resolved early enough for partials, withhold them. Use original artwork and procedural effects for the brief. If character branding or artwork is intended for public distribution, identify asset provenance and flag unresolved branding for the owner before posting.
4. **Make the fourth theme the developer demo.** Ship `themes/README.md` and a copyable minimal template (excluded from the normal picker if appropriate). Document the source and installed folders, fields, allowed effects/states, sprite dimensions and frame ordering, reload, and recovery from invalid JSON. Give one themed-text example and one sprite/state example. Time someone copying the template, editing a visible detail, reloading, and seeing it in the actual overlay. Target under five minutes. If the implementer alone performed this exercise, record that and leave the outside-developer result open.

Suggested manifest sketch for the text-only template. Align field names with existing companion conventions where practical and make the shipped example executable as written.

```json
{
  "schema_version": 1,
  "id": "mint-ink",
  "name": "Mint Ink",
  "words": { "effect": "glow", "color": "#B9FFD9", "accent": "#36CE84" }
}
```

Preserve unthemed dictation, existing interactive HUD controls, cancellation, failure and unverified-delivery feedback. Keep animations decorative and transient, legible at vertical-video scale, and stopped when hidden. The editor must remain usable while words emerge. A final transcript is evidence that recognition finished; report insertion success only from the existing delivery observer.

## Acceptance and evidence

Use an interactive Windows desktop, a real microphone and a dedicated empty Notepad document. Use harmless scripted phrases so a recording can be shared locally. A synthetic WAV, injected state payload, mock, or animated preview can help debug. Each provides different evidence from real speech and a real editor.

| Run | Evidence to record |
|---|---|
| Overlay off, then each starter | Speak a distinct phrase for every run. Record expected, recognized and actual Notepad text. Verify the finalized wording appears once at the intended caret, with no lost focus or duplicated prefix. Record any ASR disagreement separately from an insertion error. |
| Green and web themes | Capture the actual emerging text and their visually distinct effects while Notepad is receiving dictation. State whether the build showed partials or revealed finalized text. |
| Corner cat | Capture idle/silence → speech wake → single completion jump → idle. Repeat with silence and cancellation. Show that neither produced a false jump or insertion. |
| Fourth theme | Drop the new folder in the documented directory, reload, select it, speak, and show both its distinctive feature and the resulting Notepad text. Repeat discovery in a packaged build before claiming installer support. |
| Performance and failure behavior | Repeat the same short phrase at least five times off and five on, alternating, same mic/model/app. Record median and slowest release-to-visible-text times and any focus or input failures. Investigate a repeatable median slowdown above 100 ms as a proposed demo budget. Exercise invalid-pack fallback, revised partials, hidden/reduced motion and protected-field suppression with dummy text. |
| Shareable artifact | Save a short vertical clip or crop showing actual dictation, theme changes and the editor result. Retain the longer uncut acceptance evidence locally. Capture only the test document. Leave uploading a Reel, publishing releases and pushing changes to the owner. |

Deliver the implementation, working template and guide, focused regression results, and one short report with the tested revision plus working diff identity, Windows/app/model/mic, commands, observed outcomes, timings, evidence paths and outstanding rows. Use **observed**, **failed**, or **not run** for each row. If microphone access, an interactive desktop, a packaged build or an independent developer is unavailable, state exactly which claim remains open. Complete independent work and hand over the exact remaining procedure. Overall live acceptance stays open until the microphone, three starters, fourth folder and editor insertion are observed.

## Decide whether to invest further

The demo should answer two questions at a glance: “Did my voice really become text in my app?” and “Could I make my own version of that?” After a separately authorized release, distinguish Reel views and GitHub stars from repeat use and independently submitted themes. Those last two outcomes are the signal for investing in a larger extension system.
