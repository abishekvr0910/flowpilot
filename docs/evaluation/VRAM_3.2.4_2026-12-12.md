# Graphics memory (VRAM) of FlowPilot 3.2.4, by model

Measured 2026-12-12 on one laptop. Every dictation was delivered and verified in Notepad
(5 of 5 per model), so these are numbers from working runs.

## Setup

| Item | Value |
| --- | --- |
| App | FlowPilot 3.2.4, packaged `dist/FlowPilot/FlowPilot.exe` (SHA-256 `AA7236C6…`, built at `cc72cc9`). Every file in that bundle is byte-identical to the installed 3.2.4. |
| Repository at run time | `4d3a690` (same tree as `master` `352c4fb`) |
| Hardware | Intel i5-12500H, NVIDIA GeForce RTX 3050 Laptop GPU 4096 MiB (driver 610.62), Intel UHD graphics, 16 GB RAM, Windows 11 10.0.26200 |
| Audio | 5 English clips (`en-cv-006` to `en-cv-010`, 3.7–6.4 s) from `docs/evaluation/EN_HI_TA_ML_REAL_VOICE_MANIFEST.json`, played into `CABLE Input`; FlowPilot records `CABLE Output` |
| Profile | Isolated temporary config written by the runner; the user's settings are not used |
| Other apps | Chrome, Windows Terminal and the desktop were running, as on a normal day; they hold the "before" memory |

Models, as FlowPilot runs them on this PC: `base` is faster-whisper (CTranslate2) on CUDA;
`parakeet-en` is transcribe.cpp on Vulkan, on the RTX 3050; `large-v3-turbo` is
faster-whisper on CUDA with `int8_float16` (accuracy mode, GPU only).

Command, once per model:

```
python -X utf8 benchmarks/measure_vram.py --model base --limit 5
python -X utf8 benchmarks/measure_vram.py --model parakeet-en --limit 5
python -X utf8 benchmarks/measure_vram.py --model large-v3-turbo --limit 5
```

That script runs `benchmarks/run_paired_head_to_head.py --tools flowpilot --launch-flowpilot exe
--flowpilot-model <model> --limit 5 --schedule sequential --inter-trial-gap-sec 8
--no-block-prompts` and samples while it runs.

## Results (MiB)

**Whole GPU** is `nvidia-smi --query-gpu=memory.used`, sampled every 200 ms; it includes
every app on the GPU. **FlowPilot** is FlowPilot.exe's own dedicated GPU memory from the
Windows "GPU Process Memory" counter, sampled about 4 times a second; `nvidia-smi` reports
per-process memory as N/A on Windows.

| Model | Whole GPU before | Whole GPU idle, model loaded | Whole GPU peak while dictating | Peak minus before | FlowPilot after launch | FlowPilot idle, model loaded | FlowPilot peak while dictating |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `base` | 1,208 | 1,552 | 1,616 | **+408** | 223 | 305 | **369** |
| `parakeet-en` | 1,186 | 1,989 | 1,989 | **+803** | 715 | 757 | **757** |
| `large-v3-turbo` | 1,186 | 2,393 | 2,521 | **+1,335** | still loading (see below) | 1,169 | **1,297** |

- **Before:** median over 15 s with FlowPilot not running. **After launch:** median from the
  process start to the first dictation. **Idle:** median over the 8 s gaps between
  dictations. **Peak:** the highest sample inside a dictation.
- `large-v3-turbo` was still loading when the first dictation began (the runner waits a fixed
  5 s): FlowPilot's memory was 63 MiB at the median of that window and reached 1,087 MiB before the first dictation started.
- Whole-GPU rises are 38–46 MiB larger than FlowPilot's own figure. The difference belongs to
  other processes; which ones was not measured.
- After FlowPilot exited, the whole GPU read 1,225 MiB in all three runs, 17–39 MiB above that
  run's "before" reading.
- Parakeet's memory rose 42 MiB after its first dictation, then stayed flat, including during
  dictations. The Whisper models use 64–128 MiB more while transcribing than when idle, and
  `base` held 82 MiB more after its first dictation than right after launch.

On this 4 GB card the largest total seen was 2,521 MiB (accuracy mode), leaving about
1.5 GB free.

## Not measured

- GPUs other than this RTX 3050, and cards with less than 4 GB.
- Shared (system) memory used for graphics, and the Intel graphics chip, which has no dedicated memory.
- CPU-only operation, where no VRAM is used.
- Dictations longer than 6.4 s, long sessions (only 5 dictations per model), and the
  meeting notetaker.
- Spikes shorter than the sampling interval (200 ms whole GPU, about 250 ms per process).
- Other languages and models (`small`, Tamil, Polish).
