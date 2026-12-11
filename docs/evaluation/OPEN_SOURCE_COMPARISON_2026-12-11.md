# FlowPilot vs open-source offline dictation (2026-12-11)

Exploratory comparison on one laptop. Every result is reported, including the losses.

## Which apps

Leading open-source offline dictation apps for Windows, checked on GitHub on 2026-12-11:

| App | Stars | License | Latest release | Tested |
| --- | --- | --- | --- | --- |
| Handy (`cjpais/Handy`) | 42,123 | MIT | v0.10.3 (2026-12-07) | Yes |
| OpenWhispr (`OpenWhispr/openwhispr`) | 13,030 | MIT | v1.12.5 (2026-12-08) | No: its microphone, model and shortcut are set in a first-run onboarding UI and stored in browser storage, so it could not be configured reproducibly for an unattended run |
| Whispering (`EpicenterHQ/epicenter`) | 4,855 | AGPL-3.0 | — | No: local use needs a self-hosted transcription endpoint |
| WhisperWriter (`savbell/whisper-writer`) | 1,106 | GPL-3.0 | last push 2024-08 | No: unmaintained |

## Setup

- **Machine:** Intel i5-12500H, RTX 3050 Laptop 4 GB, 16 GB RAM, Windows 11. Other apps (Blender, Teams, browsers) were open, as on a normal working day.
- **Audio:** recorded clips played into VB-Cable (`CABLE Input` → `CABLE Output`). Both apps listened to `CABLE Output`; no physical microphone was used.
- **Target:** Notepad. Each trial runs `benchmarks/run_paired_head_to_head.py` with an ABBA schedule (seed 42) and verifies delivery by reading the editor.
- **FlowPilot:** packaged build from `e6215ba`, isolated profile.
  - Default mode: Whisper base.
  - Accuracy mode: large-v3-turbo, `int8_float16`.
  - Both run on the GPU on this machine.
- **Handy:** v0.10.3 MSI (SHA-256 matches the GitHub release digest; Authenticode-valid), run in portable mode. It uses its recommended English model, Parakeet Unified EN 0.6B Q8_0 (SHA-256 matches its catalog), on the GPU via Vulkan. Only these settings were changed from its defaults: microphone, onboarding done, update checks off, start hidden.
- **Clips:**
  - Tuning set: the 10 English clips in `EN_HI_TA_ML_REAL_VOICE_MANIFEST.json`, used while changes were made.
  - Held-out set: 20 English clips (3–10 s) from Google FLEURS `en_us` test (CC-BY-4.0). They were drawn with a fixed seed before any result was seen and kept out of the repository.
- **Warm-up:** one unscored Handy trial before each run, because Handy unloads its model after 5 idle minutes. Its first use after that took 13 s.

## Results

Held-out FLEURS set, 20 clips per tool per mode (two runs of 10). Latency is stop to settled text in the editor. Working set is RSS summed over each app's processes.

| Mode | Delivered first time | Mean WER | Stop-to-text p50 | Facts kept | Working set |
| --- | --- | --- | --- | --- | --- |
| FlowPilot default (base, GPU) | 20/20 | 7.43% / 13.23% | 512 / 539 ms | 17/20 | ~850 MB |
| Handy (same runs) | 20/20 | 6.35% / 3.66% | 253 / 282 ms | 18/20 | ~218 MB |
| FlowPilot accuracy (turbo, GPU) | 20/20 | 5.25% / 5.09% | 845 / 964 ms | 19/20 | ~838 MB |
| Handy (same runs) | 20/20 | 4.45% / 4.29% | 241 / 254 ms | 18/20 | ~221 MB |

Per-clip comparisons:
- **Default vs Handy, accuracy:** FlowPilot better on 2 clips, Handy on 8, tied on 10.
- **Default vs Handy, latency:** Handy faster on all 20.
- **Accuracy mode vs Handy, accuracy:** FlowPilot better on 4, Handy on 4, tied on 12. The median difference is 0 and both bootstrap CIs include 0.
- **Accuracy mode vs Handy, latency:** Handy faster on all 20.

On the tuning set with the same build, FlowPilot's default delivered text in 270 ms p50 against Handy's 283 ms, statistically a tie. On the longer held-out sentences its decode is slower; see "Where FlowPilot loses".

**Memory after one dictation** (working set / private):

| App | Working set | Private |
| --- | --- | --- |
| FlowPilot default | 845 MB | 1,814 MB |
| FlowPilot accuracy | 824 MB | 2,706 MB |
| Handy | 230 MB | 1,111 MB |

Most of FlowPilot's figure is NVIDIA's CUDA runtime. Its CPU-only default measured 337–385 MB working set in earlier runs.

## What changed because of this comparison

- **Default-vocabulary prompt echo removed** (`ce28489`). Accuracy mode sometimes transcribed the prompt instead of the speech ("glossary, GraphQL, It's not a ghost…").
- **Capitalization after list markers** (`d574bd5`). A sentence after `- `, `* `, `> `, `1) ` or a `|` cell separator is now capitalized.
- **A latency change that made things worse, reverted** (`53ca3f6`, reverted in `e6215ba`).
  - The change delayed pause pre-decoding to 20 s, and stop-to-text went from 275 to 515 ms.
  - Cause: a laptop GPU slows down when idle. Base decodes in 73–106 ms back to back, but 237–378 ms after 6 s idle. The pre-decodes kept it awake.

## Where FlowPilot loses

- **Latency:** Handy delivers in about 250 ms. FlowPilot's default takes about 270 ms on short sentences and about 525 ms on the longer held-out ones; accuracy mode takes about 900 ms.
- **Memory:** 3.7–3.9× Handy's working set and 1.6–2.4× its private memory when FlowPilot uses the GPU.
- **Default accuracy:** Whisper base is clearly behind Parakeet EN for English (about 10.3% vs 5.0% mean WER on the held-out set). FlowPilot's accuracy mode closes the accuracy gap but costs latency.
- **Platform:** Handy also ships macOS and Linux builds; FlowPilot's release scope is Windows.

## Where FlowPilot is ahead (features, not measured above)

Features in FlowPilot that Handy's settings do not offer:
- Offline meeting notes with summaries written by a local model.
- Voice editing commands.
- Writing tones.
- Snippets.
- Context-aware formatting from the text around the cursor.
- Clipboard restore after pasting.
- Verified delivery into classic consoles, Windows Terminal and Git Bash.
- A Tamil specialist model.

Handy's settings offer these:
- Custom words.
- Filler-word removal.
- Optional AI post-processing through external providers.
- Translate-to-English.
- A live overlay.
- A history.

## Evidence boundaries

- 20 clips per mode is exploratory. Latency claims would need at least 100 paired trials.
- The accuracy-mode WER difference is not significant at this size.
- One machine, with other applications running. GPU clock behavior differs between laptops and desktops.
- Read speech (FLEURS) and Common Voice sentences; no spontaneous speech, no noise.
