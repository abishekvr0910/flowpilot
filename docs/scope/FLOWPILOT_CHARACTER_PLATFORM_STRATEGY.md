# FlowPilot character platform: market research and build strategy

**Status:** research complete, decision pending from owner.
**Date:** 2026-12-09. **Market data:** GitHub REST API, measured this session; star counts are live, not remembered.
**Relationship to other docs:** this document is the market and strategy layer beneath [the shareable overlay handoff](FLOWPILOT_SHAREABLE_OVERLAY_HANDOFF.md). The handoff commissions the demo; this document decides whether the demo is worth commissioning and what it must prove. Where the two disagree, the handoff owns implementation scope and this document owns the reason.

---

## 1. Verdict

Three findings, in order of how much they change the plan.

1. **The dictation market is saturated and FlowPilot cannot win it.** Handy has **41,941 stars**, MIT, Rust, three platforms, winget and Homebrew packaging. OpenWhispr has **12,903**. Buzz has **23,390**. FlowPilot is Python/PySide6, Windows-only, unsigned, with 215-star Windows-native competitors already ahead of it on distribution. A "better dictation app" pitch is a losing position and the competitive scope already forbids the claim.

2. **Nobody owns the visible moment.** Every serious dictation app competes on transcript quality, latency, and model choice. **None of them has a theme or character pack system.** Handy markets itself as "extensible" and its entire extensibility surface is one stdin/stdout post-processing pipe plus a fixed, undecorated recording overlay — the word "theme" appears **zero times** in its README, and its 101 theme/plugin/overlay issue and PR matches are dominated by overlay *bug fixes* and drag-to-position requests, with no theme system among them. The category is empty.

3. **The adjacent category proves the demand is real and monetizable.** `BongoCat` has **25,147 stars** for a desktop pet that does nothing but react to your keyboard. `cc-haha` has **15,787** and `clawd-on-desk` **6,896** for pixel pets that watch AI coding agents work. A GitHub search for "desktop pet" returns **10,369 repositories**. People will install a character onto their desktop and screen-record it. Nobody has crossed that with dictation.

**Therefore:** the overlay is not a decoration on a dictation app. It is the only category where FlowPilot can be first, and the dictation engine underneath it is the thing that makes the character *useful* rather than a toy. Build the demo, but build it as an acquisition wedge with a retention question attached, not as a feature.

**Two hard blockers must be resolved before any public artifact:** the Doctor Doom IP problem (§6) and the install-friction problem (§8). Neither is optional, and neither is a code problem.

---

## 2. Measured market position

Live GitHub API data, 2026-12-09:

| Project | Stars | License | Stack | Platforms | Last push |
|---|---:|---|---|---|---|
| `cjpais/Handy` | 41,941 | MIT | Rust/Tauri | Win, macOS, Linux | 2026-12-08 |
| `ayangweb/BongoCat` | 25,147 | — | Rust | Win, macOS, Linux | recent |
| `chidiwilliams/buzz` | 23,390 | MIT | Python | Win, macOS, Linux | 2026-12-06 |
| `NanmiCoder/cc-haha` | 15,787 | — | TypeScript | cross | recent |
| `altic-dev/FluidVoice` | 13,521 | GPL-3.0 | Swift | macOS | — |
| `OpenWhispr/openwhispr` | 12,903 | MIT | JS/Electron | cross | 2026-12-09 |
| `anomalyco/hex` | 10,105 | MIT | Rust | Win, macOS, Linux | recent |
| `Beingpax/VoiceInk` | 7,319 | custom | Swift | macOS | 2026-12-08 |
| `rullerzhou-afk/clawd-on-desk` | 6,896 | — | JS | cross | recent |
| `zachlatta/freeflow` | 3,204 | MIT | Swift | macOS | — |
| `ideasman42/nerd-dictation` | 1,951 | GPL-3.0 | Python | Linux | — |
| `peteonrails/voxtype` | 1,877 | MIT | Rust | Linux | — |
| `amicalhq/amical` | 1,694 | MIT | TS | Win, macOS | — |
| `crosswk/SayIt` | 523 | AGPL-3.0 | TypeScript | Win, macOS | — |
| `AbhishekBarali/SpeakoFlow` | 417 | MIT | Rust | Win, macOS, Linux | — |
| `drajb/whisper-local` | 215 | MIT | Python | Win, macOS | — |
| **FlowPilot** | — | MIT | Python/PySide6 | Windows | — |

Read the Windows column against the total. On macOS and Linux there are mature, well-starred options. On Windows the best-backed offline dictation apps are `hex` (10.1k, Rust), `amical` (1.7k), and then a cliff to `SayIt` (523), `SpeakoFlow` (417), and `whisper-local` (215). The Windows-native field is thin — not because demand is low, but because Windows is where system integration is hardest and where everyone aims their cross-platform build anyway.

**The uncomfortable comparison:** the top of this table is won by packaging and reach, not by engine quality. Handy's whisper/Parakeet stack is not meaningfully better than anyone else's — faster-whisper is public. Handy won because it ships as `winget install cjpais.Handy`, a `brew` cask, a `.deb`, and a signed binary on a real domain with a Discord. FlowPilot's published artifact is **v3.1.3, unsigned**, requiring a Python install. That gap, not the overlay, is the reason FlowPilot has no stars today.

---

## 3. What the market actually competes on, and the one axis left open

| Axis | Who wins | Can FlowPilot win? |
|---|---|---|
| Raw ASR accuracy | Nobody uniquely — everyone uses Whisper or Parakeet | No. Shared upstream. |
| Latency to paste | Handy (Rust, native), FluidVoice (macOS) | No, not in Python. Must be *adequate*, not best. |
| Model choice / BYOK | OpenWhispr (local + cloud + BYOK) | Partly. FlowPilot is offline-only by design — that is a *feature*, not a gap. |
| Onboarding / install | Handy (three package managers) | Not yet. Fixable, and mandatory. |
| Rewrite & command layer | Wispr Flow (closed), VoiceInk (custom models) | Contested. FlowPilot has FactGuard + local repair already. |
| **Visible, shareable presence** | **Nobody** | **Yes — empty category.** |
| **User-extendable appearance** | **Nobody** | **Yes — empty category.** |

The last two rows are the entire thesis. They are also the only two rows where being first is possible, because a theme ecosystem is a *social* moat: once twenty developers publish packs, "FlowPilot" stops meaning "a dictation app" and starts meaning "the one you can skin." No amount of Rust gets Handy there without redesigning its overlay from a fixed Tauri window into a declarative renderer.

**Structural evidence that Handy cannot follow quickly:** its overlay is a Tauri WebView positioned per-platform, disabled by default on Linux because it steals focus, and currently the subject of focus-stealing and stale-pixel bug reports. Turning that into a pack-driven, focus-safe, per-character animation runtime is a rewrite of the least-loved part of their app — for a maintainer whose stated pitch is "one tool, one job." FlowPilot already has the opposite: a native, `WS_EX_NOACTIVATE`, 30 FPS, always-on-top QPainter HUD with thirteen animated companions and a visibility controller. **The hard part of the platform already exists in FlowPilot and is the part Handy would have to build from scratch.**

---

## 4. What to reuse, and what not to

The question "which existing open-source app could we use" has a more useful answer than "fork Handy."

**Do not fork, do not switch stacks.** Handy is MIT and technically forkable, but a fork inherits a competitor's identity, its issue tracker, and its Rust/Tauri build chain, and abandons the thirteen companions, the visibility controller, the audio ducker, and the injection verifier that make FlowPilot's HUD possible. The gap is not engine code — it is presentation architecture, and FlowPilot already has it. Python + QPainter is fully capable of every effect in the brief (glow, particle pulse, per-frame sprites, gradient text); the constraint is renderer *design*, not language speed.

**Reuse these components as dependencies (already partly in place):**

| Need | Reuse | Status in FlowPilot |
|---|---|---|
| ASR | `faster-whisper` / CTranslate2 | Present |
| CPU-optimised ASR | ONNX Runtime + Parakeet/IndicConformer | Harness present (`engine/onnx_asr/`) |
| VAD | Silero ONNX | Present |
| Audio capture | `sounddevice` + `soundfile` | Present |
| Win32 injection + verification | own `text_injector.py` | Present, and better than most competitors |
| Sprite/effect rendering | Qt `QPainter`, `QGraphicsEffect` | Present |

**Reuse these *patterns* (mechanism, not code):**

| Source | Pattern worth copying | Why |
|---|---|---|
| Handy | `winget`/`brew` one-line install + signed release + real domain + Discord | This is the actual star engine. §8. |
| Handy | stdin/stdout post-processing hook contract (text in, text out, 30 s timeout, fail-open to original) | Exact precedent for a **host adapter** that lets another engine drive FlowPilot's overlay. §7. |
| BongoCat | Pack-as-directory with a manifest and asset folder; hot-reload without restart | Proven model for user-supplied characters. |
| BongoCat / Mate-Engine | Graceful "no model loaded" state and a preview before applying | Prevents the classic broken-pack first impression. |
| OpenWhispr | Model manager UI that shows size, download state, and disk cost | FlowPilot's downloader is functional but not *legible*. |
| Buzz | Transcription history as a first-class surface, not a debug log | Retention after the clip is forgotten. |
| Raycast / HACS / Spicetify | Submission review + a single canonical index page + per-pack README | Turns packs into a directory rather than a graveyard. |

**Nothing should be copied that is GPL/AGPL** (FluidVoice, voxtype, SayIt, nerd-dictation) unless FlowPilot relicenses; that would end the MIT stance and the "use it anywhere" story. FlowPilot is MIT today and should stay MIT — the platform play depends on permissive licensing.

---

## 5. The real cost of the demo: partial text does not exist yet

This is the load-bearing technical finding, and it is not visible from the handoff.

The handoff's increment 1 says "handle a partial as a revisable preview… animate the real final words as they arrive." In the current tree that means:

- The HUD **paints no speech text at all today**. `floating_hud.py` paints characters, toast messages, and indicators; there is no transcript surface, no text layout, no wrap/clip logic. Word emergence is a new subsystem, not a parameter.
- `partial_transcript` is emitted only from the prefix checkpoint path in `orchestrator.py`, which requires **≥2.8 s of audio**, polls every **0.85 s**, and only fires when the split point advances by **≥1.6 s**, and is gated on `enable_streaming_prefix`.

So for a 15-second vertical clip, the earliest possible on-screen partial lands around **3.5 s in**, and subsequent updates arrive roughly every **1.6 s**. "Words emerge as you speak" will read as three or four chunky blocks, not a stream.

**Consequences for the plan, in order:**

1. **Do not promise streaming word emergence in the first demo.** Promise *reveal*: the finalized utterance animates on word by word over ~600–900 ms with the theme's effect. This is deterministic, needs no engine change, looks identical on a 15-second vertical clip, and cannot desync from the real transcript. It also keeps the handoff's "never delay delivery to finish an animation" invariant trivially true, because the reveal is triggered by text that has *already* been delivered.
2. **Add a HUD text surface as its own increment** — bounded, non-activating, wrapped, clipped, with a max-height and a fade. Do not grow it into a chat log.
3. **Treat live partials as increment 2**, behind measurement: raise the poll cadence only if median release-to-visible-text does not degrade. The handoff's 100 ms budget is the gate. This is the one place where "revisit the recognizer" could legitimately happen — but the answer is probably a faster *preview* decode of the same audio, not a different provider.

Recording this honestly is better than discovering it during the acceptance run.

---

## 6. The Doom problem: you cannot ship Doctor Doom

Doctor Doom is Marvel's. The mask, the armour, the name, "DOOM" as a wordmark, and Latveria are protected. Marvel/Disney enforce against free fan art in app stores and against fan projects with audiences — and a GitHub release plus a vertical clip is exactly an audience. Shipping a Doom-pack (or driving stars with a clip of one) converts a clean MIT project with a hard rights position into a takedown target, and it contradicts two already-written commitments in this repo: [companions.md](companions.md) ("not a copy of another app or character franchise", "a rights review finds no copied franchise art") and the handoff's own instruction to flag unresolved branding.

**What is not protected:** the *effect*. Green arcane glow on emerging words, a radial energy pulse, a shadow that deepens as text lands — effects and colour treatments are not copyrightable, and "green magic" is a genre, not an asset. The brief's value is in the effect, and the effect is safe.

Three routes, and a recommendation:

| Route | What ships | Rights | Verdict |
|---|---|---|---|
| A. Literal Doom in the repo | Marvel character design, name, palette | Infringing | No. |
| B. Original archetype in the same register | Original armoured sorcerer, original name, green/verdigris arcana, masked silhouette | Clean | **Recommended** |
| C. Doom as a user-local pack only | User drops their own art into `themes/`; never in repo, release, or marketing | User's own use | Allowed, and worth saying out loud |

**Recommendation: B as the product, C as a stated right.** Ship an original character — name it **Verdigris** (oxidised-bronze armour; green patina; original, pronounceable, searchable, and thematically exact for an armoured arcane figure) with the effect **"Verdant Arcana."** Then put one line in `themes/README.md`: *"We ship no franchise characters. Your desktop is yours — put whatever you like in your local themes folder. The marketplace and the release archive stay clean."* That line is worth more than the character, because it is the platform's constitution, and it is the rule that keeps the store reviewable a year from now.

If you want the Doom *recognition* for the launch clip without the exposure: the silhouette register (armoured, masked, green energy, commanding) plus the name Verdant Arcana already reads as "the Doom one" to anyone who knows, and it is a claim nobody can take from you.

---

## 7. Architecture that makes "bring your own creativity" real

The platform is not a marketplace. A marketplace with no host app is a graveyard — every failed plugin store in history shipped the store before the host. The platform is three small things, and FlowPilot already has two of them.

**1. A documented event bus.** Today the HUD receives raw `StateBridge.state_changed(dict)` payloads. Themes must not parse engine dicts. Introduce a narrow, versioned event surface:

```python
# engine/speech_events.py
@dataclass(frozen=True)
class SpeechEvent:
    kind: Literal["session_started", "speech_onset", "partial_text",
                  "utterance_final", "delivery_confirmed", "session_ended"]
    session_id: str
    text: str = ""          # never present on delivery_confirmed
    confidence: float = 0.0
    revision: int = 0       # partials increment; final is authoritative
```

Theme renderers and third-party hosts both consume this and only this. It is the SDK. Version it (`schema_version`) and never break it silently.

**2. A data-only pack format.** A folder is the API:

```
themes/verdant-arcana/
  theme.json
  assets/idle.png  assets/speak_1.png ... (optional)
```

`theme.json` declares palette, word effect, and optional sprite states. Loading is: discover → validate → **swap atomically or keep the previous theme** → cache decoded frames outside the paint loop → never execute contributor code. Bounded dimensions, bounded file count, bounded decode, path-confined to the pack. The handoff's sketch is right; it underspecifies the *validation* and *cache* rules, which are the parts that make a community folder safe. No scripting, no `subprocess`, no network, ever — a theme that wants code gets rejected, and that constraint is what makes "install a stranger's pack" defensible.

**3. A host adapter, which is the actual platform move.** Because `SpeechEvent` is documented and the renderer is decoupled, the HUD can be driven by *any* dictation engine, not just FlowPilot's. This is the strategic escape from §2: instead of out-building a 42k-star Rust app, FlowPilot becomes the thing Handy's users install *alongside* it.

Honest limits of that idea:
- Handy's only outbound surface is the post-processing pipe (text in, text out) and CLI toggle flags. That yields `session_started`, `utterance_final`, and `delivery_confirmed` — **no partials**, so live word emergence is FlowPilot-host-only. An external host gets a character that wakes on the hotkey, reacts to microphone level, and stamps the delivered text.
- That reduced mode is still novel (nobody has a dictation companion at all) and it is portable to every engine with a hotkey.
- Cost: a small loopback IPC listener, a documented bridge recipe, and a decision to support a competitor's app. That last one is a brand choice, not a technical one.

Sequence it *after* the demo proves the effect. Do not build the adapter first; build it once someone asks for it.

---

## 8. What actually produces stars

The naive read of Handy's 41,941 stars is "good offline dictation wins." The accurate read is "a free, signed, one-command-install offline dictation app arrived exactly when Wispr Flow's subscription made people look for one, and it had a domain, a Discord, and three package managers." Distribution plus timing, not engine quality.

Applied to FlowPilot, in strict priority order:

1. **One-command install.** `winget install FlowPilot` is worth more stars than any character. Today: unsigned, Python-required, manual. This is the single highest-leverage item on the list and it is *not* the overlay. It requires: publisher identity/EV cert (already scoped as feature 17), a winget manifest, and a release page that is not a git checkout.
2. **A 12-second vertical clip that is legible at arm's length.** Character on the right, words landing on the left, real app visible. No dialogue, no intro. The clip is the distribution channel; every other item supports it.
3. **A 5-minute contributor path.** The handoff's fourth theme is the right idea: a stranger clones, copies `themes/_template`, edits a colour, reloads, sees it. If it takes longer than five minutes the platform story is dead on arrival, and it will be measured by someone else, not by you.
4. **One canonical pack directory** (a repo + a docs page, not a store). Ship it when pack #4 exists, not before.
5. **A "one tool, one job" answer for the sceptics.** The most common hostile comment on any overlay app is "why does a dictation tool need a cartoon." The answer must be one line: *unthemed dictation is the default; the overlay is off until you choose it; it never steals focus and never sees your text go anywhere but your app.* The handoff's opt-in design is what makes this answerable.

**What will not produce stars:** feature parity with Handy, "100% better than Wispr Flow" claims (already forbidden by [competitive.md](competitive.md)), a bigger settings dialog, or more companions nobody designed.

---

## 9. Where "better" can be claimed, and where it cannot

The brief asks for "better than all existing applications." That claim has no denominator and the competitive scope explicitly refuses it. Replace it with four claims that are measurable, and one honest concession:

| Claim | Measurement | Confidence |
|---|---|---|
| Only dictation app with a user-extendable appearance system | Existence: zero competitors with a theme pack format | Certain (verified above) |
| Only one whose overlay provably never steals focus | `WS_EX_NOACTIVATE` + `WindowDoesNotAcceptFocus` + existing test coverage | High — already implemented, needs a recorded run |
| Only one that verifies text actually landed | `delivery_observer.py` + `InjectionStatus` truthfulness | High — already implemented, and genuinely rare |
| Offline by construction, not by setting | No egress in dictation path; `local_llm` blocks proxies and redirects | Certain by design |
| **Concession:** not the fastest, not cross-platform, not the most accurate | vs. Handy/FluidVoice | State it first, in public, before someone else does |

"Fastest" is the wrong fight in Python. "Most trustworthy and most yours" is winnable and defensible.

---

## 10. Recommended sequence with gates

Each phase ends in something observable, and each has a kill condition. Do not start a phase before its predecessor's gate passes.

| Phase | Build | Gate (observable) | Kill if |
|---|---|---|---|
| 0 | HUD text surface + `SpeechEvent` bus + reveal-on-final | A spoken phrase reveals in the HUD while Notepad receives the same text; release-to-visible-text median unchanged within 100 ms | Reveal costs >100 ms median or the HUD takes focus |
| 1 | `theme_loader` + data-only `theme.json` + **Verdigris / Verdant Arcana** + reload action | Malformed pack keeps previous theme and shows a readable error; drop-in reload works with no restart | Any theme path can execute code or reach the network |
| 2 | Spider-Man-register + Corner Cat starters through the same parser | Three distinct looks, one parser, zero starter-ID branches in core | Core needs a branch per starter |
| 3 | 5-minute template + `themes/README.md` + the rights line | An outside person (not the implementer) ships a theme in <5 min, timed | It takes the implementer >10 min |
| 4 | The 12-second clip, then signed + winget-packaged release | Someone who is not you installs, dictates, and records a clip | Install still needs Python |
| 5 | Host adapter (`SpeechEvent` over loopback) for third-party engines | Handy, driving FlowPilot's overlay, reacts to a real dictation | No third party asks for it |

Order matters more than it looks: phase 4 is placed *after* the themes but it is the phase that determines whether phases 0–3 were worth doing. Ship the install path even if the themes slip.

**Status 2026-12-09 — phases 0 and 1 delivered.** One deliberate deviation: the text surface is a separate `ThemeOverlay` window anchored to the HUD, not a growable HUD, so the fixed-size click target and the 13 companions stay untouched. Evidence: `docs/testing/theme-overlay-evidence/20261209-222330-*` (earlier runs in `_superseded/`; 8/8 live checks, foreground never left Notepad, reveal 0→9 words in ~532 ms, malformed pack skipped, drop-in reload without restart). Phase 0's latency gate is met by construction rather than by measurement of the release path: the reveal consumes `final_event_from_state`, which is emitted after injection, so it cannot add release-to-text latency. Phases 2–5 remain open.

**Status 2026-12-10 — phase 2 started, then stopped.** On 2026-12-09 the owner approved phase 2 (Corner Cat, a timed 5-minute contributor test, and a live-microphone check). The implementing OpenCode session reached its provider's free-usage limit at 23:02 that night. It left a Corner Cat painter and perch mode, committed as `f0138f6` and marked WIP. The cat is not registered in `BUILTIN_CHARACTERS`, no pack uses it, and the app never drives perch mode. The contributor test and the live-microphone check have not been run.

**Status 2026-12-10 (later) — phase 2 delivered.** Corner Cat is registered and ships as `themes/corner-cat`; it perches, sleeps, wakes on speech and hops once per delivered utterance. The rules are in pure Python (`ui/perch_behavior.py`, 22 tests), and core has no starter-ID branch: the parser and painter dispatch on `character.renderer`. A live real-audio run passed 8/8 (`docs/testing/theme-overlay-evidence/20261210-203321-*`). Two parts of the gate are not met yet: an *outside* developer shipping a pack in under 5 minutes (only the implementer's 7.9 s is recorded), and a physical-microphone run.

**Do not build:** a marketplace, an account system, cloud sync for themes, or a scripting API. Each converts a small defensible product into a moderation and security liability before there is a single third-party pack.

---

## 11. Risks

| Risk | Severity | Mitigation |
|---|---|---|
| Franchise IP in a shipped pack or launch clip | High — takedown, repo strike | §6: original character, user-local packs, stated rights line |
| Decorative churn: install → screen-record → uninstall | High — stars without users | Track repeat use and independently submitted packs, exactly as the handoff's §"Decide whether to invest further" requires. Stars are not the metric. |
| Python performance ceiling makes the character feel laggy | Medium | Reveal is post-delivery, so it cannot slow dictation; decouple animation tick from paint cost; cache decoded frames |
| Theme pack as a malware/asset-smuggling vector | Medium | Data-only, bounded decode, path-confined, no code execution, review the index |
| Solo-maintainer bandwidth | High | Phases are independently shippable; killing at any gate leaves a working app |
| The overlay is judged unserious by developers | Medium | Opt-in default off, zero focus theft, and the "one line" answer from §8 |
| Claiming superiority without the paired evaluation | Medium | [Feature 29](competitive.md) stays the only place a comparative claim can come from |

---

## 12. Decisions needed from the owner

> **Decided 2026-12-09 (owner approval of phases 0–1):** #1 — the original Verdant Arcana / Verdigris character, with no franchise IP shipped; #2 — reveal on the finalized transcript at about 700 ms, with no engine rewrite for live partials. #3–#5 are still open.

1. **Character name and rights route** — accept Verdant Arcana + Verdigris (recommended), or choose another original name, or accept the takedown risk. This blocks phase 1.
2. **Reveal-on-final vs. live partials for the demo** — recommended: reveal-on-final (§5), partials as a measured phase-2 upgrade.
3. **Star target's real meaning** — is the goal (a) a demo that converts to installs, or (b) a developer platform with third-party packs? They have different phase-4 priorities: (a) needs winget and the clip; (b) needs the template, the index, and one outside contributor. Recommendation: (a) now, (b) only if a stranger ships a pack unprompted.
4. **Whether the overlay may ever host a third-party engine** (§7). Saying yes is the biggest ceiling increase available and the biggest brand change.
5. **License stays MIT** — confirm, because the platform story depends on it and any GPL reuse would end it.

---

## Appendix: sources

Live GitHub API, 2026-12-09: repository metadata for `cjpais/Handy`, `OpenWhispr/openwhispr`, `chidiwilliams/buzz`, `Beingpax/VoiceInk`, `altic-dev/FluidVoice`, `zachlatta/freeflow`, `anomalyco/hex`, `amicalhq/amical`, `peteonrails/voxtype`, `ideasman42/nerd-dictation`, `crosswk/SayIt`, `AbhishekBarali/SpeakoFlow`, `drajb/whisper-local`, `VocaHQ/vocalinux`, `ideaplexa/voicetypr`, `kstonekuan/tambourine-voice`, `opennookorg/betterwispr`; star counts for `ayangweb/BongoCat`, `qianyiai/KuroCat`, `chanke17/KuroCat`, `NanmiCoder/cc-haha`, `rullerzhou-afk/clawd-on-desk`, `shinyflvre/Mate-Engine`, `Chingyim/Clack-Clack`, `pixelomer/Shijima-Qt`; issue search `repo:cjpais/Handy theme OR plugin OR extension OR overlay in:title` (101 results, no theme feature); Handy README read in full (zero occurrences of "theme"; post-processing hook and CLI flags verified).

Codebase facts verified in this session: `ui/floating_hud.py` paints no transcript text; `FloatingHUD` styles are `mascot`/`kitty`/`edge_line`/`wave_bar` and 13 builtin companions are declared in `engine/companion_assets.py`; `engine/orchestrator.py:477-530` is the only `partial_transcript` emitter (≥2.8 s audio, 0.85 s poll, 1.6 s advance, `enable_streaming_prefix`); no `themes/` directory exists; `pyproject.toml` declares MIT and `LICENSE` is present; `.github/workflows/ci.yml` and one issue template exist.
