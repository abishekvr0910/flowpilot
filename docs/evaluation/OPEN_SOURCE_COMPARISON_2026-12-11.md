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

Held-out FLEURS set, 20 clips per tool per mode (two runs of 10). Latency is stop to settled text in the editor. Working set is RSS summed over processes matched by name. **This undercounts Handy:** its UI runs in WebView2 child processes that the runner did not count (corrected below).

| Mode | Delivered first time | Mean WER | Stop-to-text p50 | Facts kept | Working set |
| --- | --- | --- | --- | --- | --- |
| FlowPilot default (base, GPU) | 20/20 | 7.43% / 13.23% | 512 / 539 ms | 17/20 | ~850 MB |
| Handy (same runs) | 20/20 | 6.35% / 3.66% | 253 / 282 ms | 18/20 | ~218 MB, `handy.exe` only |
| FlowPilot accuracy (turbo, GPU) | 20/20 | 5.25% / 5.09% | 845 / 964 ms | 19/20 | ~838 MB |
| Handy (same runs) | 20/20 | 4.45% / 4.29% | 241 / 254 ms | 18/20 | ~221 MB, `handy.exe` only |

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
| Handy, `handy.exe` only | 230 MB | 1,111 MB |
| Handy, with its WebView2 processes | 696 MB | 1,400 MB |

The last row was measured later the same day over Handy's whole process tree (9 processes). FlowPilot runs in one process. Most of FlowPilot's figure in Whisper GPU mode is NVIDIA's CUDA runtime; its CPU-only default measured 337–385 MB working set in earlier runs.

## What changed because of this comparison

- **Default-vocabulary prompt echo removed** (`ce28489`). Accuracy mode sometimes transcribed the prompt instead of the speech ("glossary, GraphQL, It's not a ghost…").
- **Capitalization after list markers** (`d574bd5`). A sentence after `- `, `* `, `> `, `1) ` or a `|` cell separator is now capitalized.
- **A latency change that made things worse, reverted** (`53ca3f6`, reverted in `e6215ba`).
  - The change delayed pause pre-decoding to 20 s, and stop-to-text went from 275 to 515 ms.
  - Cause: a laptop GPU slows down when idle. Base decodes in 73–106 ms back to back, but 237–378 ms after 6 s idle. The pre-decodes kept it awake.

## Where FlowPilot loses

- **Latency:** Handy delivers in about 250 ms. FlowPilot's default takes about 270 ms on short sentences and about 525 ms on the longer held-out ones; accuracy mode takes about 900 ms.
- **Memory (corrected):** in Whisper GPU mode FlowPilot used about 1.2× Handy's whole-tree working set (845 vs 696 MB) and 1.3–1.9× its private memory. The first version of this report compared it with `handy.exe` alone and said 3.7–3.9×; that was wrong.
- **Default accuracy:** Whisper base is clearly behind Parakeet EN for English (about 10.3% vs 5.0% mean WER on the held-out set). FlowPilot's accuracy mode closes the accuracy gap but costs latency.
- **Platform:** Handy also ships macOS and Linux builds; FlowPilot's release scope is Windows.

## Follow-up: FlowPilot on Handy's model

The gaps above came from the model and the pipeline, not the machine:
- **Model:** Whisper pads every utterance to a 30 s window; Parakeet decodes only the audio it gets and is more accurate on English.
- **Pipeline:** Handy decodes while you speak, so at stop only the last moment is left. FlowPilot decoded everything after stop and also waited a fixed 150 ms tail.
- **Memory:** FlowPilot's GPU mode loads NVIDIA's CUDA libraries (about 500 MB of working set); transcribe.cpp uses Vulkan.

So FlowPilot gained a `parakeet-en` model (`8e3528d`): the same Parakeet Unified EN 0.6B Q8_0 file Handy uses, run through transcribe.cpp 0.6.0 on Vulkan. It decodes while you speak and skips the post-roll when you had already stopped talking. Whisper stays the model for other languages.

**Result** (held-out FLEURS set, same two runs of 10 per tool, ABBA; FlowPilot from source at `36e2b05`, Handy running alongside):

| | Delivered first time | Mean WER | Stop-to-text p50 | Facts kept | Peak RSS |
| --- | --- | --- | --- | --- | --- |
| FlowPilot `parakeet-en` | 20/20 | 5.37% / 4.44% | 178 / 229 ms | 18/20 | 385 MB |
| Handy (same runs) | 19/20 | 7.06% / 4.25% | 264 / 270 ms | 17/19 | 218 MB |

- **Accuracy:** FlowPilot better on 5 clips, Handy on 3, tied on 11. Both bootstrap CIs include 0: equivalent, not better.
- **Latency:** FlowPilot faster on 13 clips, Handy on 5, 1 tie. Both CIs include 0, so this is not shown to be faster either.
- **Delivery:** Handy missed one clip (no text within 15 s); FlowPilot delivered all 20.
- **Memory:** the runner counted only `handy.exe` here (218 MB). Counted whole, Handy's tree is 696 MB; see the packaged run below.
- **First live attempt:** in the very first Parakeet run, FlowPilot captured the audio and then delivered nothing, with no error, and the run was stopped. It did not happen in the 45 FlowPilot trials since (source and packaged); the cause is not known.

**Packaged build** (`36e2b05`, exe `E9696D06…`; same clips, ABBA, Handy running alongside):

| | Delivered first time | Mean WER | Stop-to-text p50 | Facts kept | Peak RSS |
| --- | --- | --- | --- | --- | --- |
| FlowPilot `parakeet-en` | 20/20 | 6.71% / 5.44% | 139 / 194 ms | 18/20 | 421 / 372 MB (one process) |
| Handy (same runs) | 20/20 | 6.26% / 4.29% | 269 / 273 ms | 18/20 | 219 MB `handy.exe` only; 696 MB with its WebView2 processes |

- **Latency:** FlowPilot faster on 15 clips, Handy on 3, 2 ties. The median difference is −158 ms (95% CI −185 to −39) and −126 ms (−179 to −5). Both CIs exclude 0, but 20 pairs is below the 100 this report asks for before a firm latency claim.
- **Accuracy:** FlowPilot better on 4 clips, Handy on 4, tied on 12. Both CIs include 0: equivalent. The two apps run the same model; the WER differences come from formatting (FlowPilot's punctuation and number handling) and from small timing differences in what each decoded.
- **Memory:** FlowPilot's one process (372–421 MB) is smaller than Handy's whole tree (696 MB working set), measured the same way.
- **First dictation of a new build:** 6.8 s. The GPU driver compiles the pipelines once per new executable; the next launch of the same build took 326 ms for its first dictation. FlowPilot now runs a short warm-up decode when the model loads (`d85d0be`), moving that wait to startup.

**Without an NVIDIA GPU** (same model and PC, six of the clips, time from stop to text inside the engine):

| Runs on | While-you-speak decoding | One decode at stop |
| --- | --- | --- |
| RTX 3050 | 225 ms | 148 ms |
| Intel UHD graphics | 568 ms | 367 ms |
| Processor only (i5-12500H) | 1,254 ms, 2 cores busy while speaking, 1.2 GB RSS | 716–940 ms |

So the setup wizard recommends the model only where Vulkan finds a graphics chip. For short clips one decode at stop is quicker in this test; for 30 s of speech it took 7.6 s on the RTX 3050, 1.6 s on the Intel chip and 4.2 s on the processor, which while-you-speak decoding avoids.

**Equivalence verdict for English:** the same model with the same accuracy. On these 20 clips FlowPilot delivered text sooner after stop and used less memory than Handy's process tree. It is not shown to be more accurate. This holds for `parakeet-en`, which needs a 731 MB download; the bundled default (Whisper base) is still behind Handy, as in the first table.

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
