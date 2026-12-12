# FlowPilot release artifact manifest

Publication status checked 2026-12-12. The latest published application release is [v3.2.5](https://github.com/abishekvr0910/flowpilot/releases/tag/v3.2.5), built at `5a62dbf` (first record below). Its installer SHA-256 is `9dd10dfb59413f9cff57f0cbb639d5c5d1553e69b96871be3218194459438883`; its ZIP SHA-256 is `05b5a9ffed073c2859f0c2e3c409ffe01aabd115cff7d6a7cbcef11b92021080`. Both are unsigned. [v3.2.4](https://github.com/abishekvr0910/flowpilot/releases/tag/v3.2.4) and [v3.2.3](https://github.com/abishekvr0910/flowpilot/releases/tag/v3.2.3) were published on 2026-12-11 (second and third records).

The v3.2.5 and v3.2.4 records and the first v3.2.3 record below are published builds. The other 3.2.x entries are local build records whose bytes were not published. Do not attribute later source changes to earlier binary bytes. See [current status](../STATUS.md).

## Published build record: v3.2.5, Windows x64 (2026-12-12, built at `5a62dbf`)

| Item | Value |
| --- | --- |
| Target platform | Windows 10/11 x64 |
| Source | `release/3.2.5` at `5a62dbf`: `master` `124518d` plus the version number. Later commits on that branch change only documents. |
| Portable ZIP | `FlowPilot-v3.2.5-windows-x64.zip` (`278,114,537` bytes, `129` notice files, CRC passed) |
| Portable ZIP SHA-256 | `05B5A9FFED073C2859F0C2E3C409FFE01AABD115CFF7D6A7CBCEF11B92021080` |
| Installer EXE | `FlowPilot-Setup-v3.2.5.exe` (`218,496,275` bytes / `208.37 MB`) |
| Installer SHA-256 | `9DD10DFB59413F9CFF57F0CBB639D5C5D1553E69B96871BE3218194459438883` |
| Packaged EXE | `dist/FlowPilot/FlowPilot.exe` (`16,829,515` bytes, `FileVersion` `3.2.5.0`) |
| Packaged EXE SHA-256 | `8A20DBE580152FC49C5EF60A3664D172050A7CE459830D5BB4E3FE89EA2F8029` |
| Authenticode signing | `NotSigned` (`UNSIGNED_PILOT`). See [code signing](CODE_SIGNING.md). |
| Observed verification | Frozen self-test passed. Interactive `--require-all` desktop gate with this build, second run: **`89 total, 89 passed, 0 skipped, 0 failed`** (`227.58s`). The first run, on a PC running at about half its usual speed (`519.16s`), had 2 failures: a status check in the recovery suite that came after the status had timed out, and a temporary script file in the Slice 1 suite that Windows would not reopen (cause not established). Each suite then passed 6 of 6 on its own. Two packaged `parakeet-en` dictations into Notepad were delivered word for word. Silent upgrade from 3.2.4: exit 0, 417 of 417 bundle files identical, none left over, no change in the user folder; the installed self-test passed. |
| Manual 7-app check | Passed by hand (owner sign-off 2026-12-12, per-trial details not recorded, [ledger](../testing/SEVEN_APP_CHECK_v3.2.5.md)). |
| Not done for this build | A Wispr Flow head-to-head, code signing, a test of the uninstaller's cleanup. |

## Published build record: v3.2.4, Windows x64 (2026-12-11, built at `cc72cc9`)

| Item | Value |
| --- | --- |
| Target platform | Windows 10/11 x64 |
| Source | `fix/polish-3.2.4` at `cc72cc9` (PR #22). Later commits on that branch change only documents and the installer script's checksum file, not the app. |
| Portable ZIP | `FlowPilot-v3.2.4-windows-x64.zip` (`305,979,644` bytes, `101` notice files, CRC passed) |
| Portable ZIP SHA-256 | `F5B7DE7660D59C18AA8FD620687E83C51D633C53AE5B09461C647DA1B64E5DFF` |
| Installer EXE | `FlowPilot-Setup-v3.2.4.exe` (`237,923,830` bytes / `226.90 MB`) |
| Installer SHA-256 | `A82786E451E0B1297B1888DFCFDCE985030251A85FBA446D7342689EFB060CB3` |
| Packaged EXE | `dist/FlowPilot/FlowPilot.exe` (`16,835,976` bytes, `FileVersion` `3.2.4.0`) |
| Packaged EXE SHA-256 | `AA7236C6DB70F9F63DF5E694BD7AF6B28E8AACD4AED22D5B95DB659C65A07E4C` |
| Authenticode signing | `NotSigned` (`UNSIGNED_PILOT`). See [code signing](CODE_SIGNING.md). |
| Observed verification | Frozen self-test passed. Interactive `--require-all` desktop gate with this build: **`89 total, 89 passed, 0 skipped, 0 failed`** (`205.82s`). Silent upgrade from 3.2.3 exited 0, kept the settings file unchanged, and the installed exe hash matches; the installed app's self-test passed. |
| Not done for this build | The manual 7-app check (last done on the 3.2.3 build), a Wispr Flow head-to-head, code signing. |

## Published build record: v3.2.3, Windows x64 (2026-12-11 rebuild at `d85d0be`)

| Item | Value |
| --- | --- |
| Target platform | Windows 10/11 x64 |
| Source | `feat/v323-runtime-fixes-and-release` at `d85d0be`: `36e2b05` plus a Parakeet warm-up at load and whole-process-tree memory in the paired runner |
| Portable ZIP | `FlowPilot-v3.2.3-windows-x64.zip` (`305,968,474` bytes) |
| Portable ZIP SHA-256 | `58FC3379A1448C66C0BBBD15F1A6CB6A0972BE14F2851FFE27709658438AE3C8` |
| Installer EXE | `FlowPilot-Setup-v3.2.3.exe` (`237,963,885` bytes / `226.94 MB`). The first installer run was stopped by low system memory; it was rebuilt from the same app bundle and the partial file deleted. |
| Installer SHA-256 | `E2D945CFA282A32B3F1817C2835F0812BF5C89DFC7B243F96211163C73CDE3D2` |
| Packaged EXE | `dist/FlowPilot/FlowPilot.exe` (`16,829,953` bytes) |
| Packaged EXE SHA-256 | `080C4DDA202AFB57B4A9A94D8D996865805A707BB32691C666B60454D84D192D` |
| Authenticode signing | `NotSigned` (`UNSIGNED_PILOT`). See [code signing](CODE_SIGNING.md). |
| Observed verification | Frozen self-test passed. Interactive `--require-all` desktop gate at `d85d0be`: **`88 total, 88 passed, 0 skipped, 0 failed`** (`204.25s`). Installed silently (exit 0); the installed exe hash matches. Live check with these bytes on `parakeet-en`: 3/3 delivered, 227/98/161 ms stop to text. With the owner's config the installed app loads transcribe.cpp on Vulkan (352 MB working set, no CUDA libraries). |
| Still open | Wispr Flow head-to-head (Wispr's saved microphone is still the headset), code signing, PR approval. The 7-app check passed by hand (owner sign-off, [ledger](../testing/SEVEN_APP_CHECK_v3.2.3.md)). |

## Local build record: v3.2.3, Windows x64 (superseded 2026-12-11 rebuild at `36e2b05`, installed until `d85d0be`)

| Item | Value |
| --- | --- |
| Target platform | Windows 10/11 x64 |
| Source | `feat/v323-runtime-fixes-and-release` at `36e2b05`: Parakeet English (`parakeet-en`, transcribe.cpp on Vulkan, decoding while you speak), post-roll only while speech continues, Settings `small`/`tiny` fix |
| Portable ZIP | `FlowPilot-v3.2.3-windows-x64.zip` (`305,967,636` bytes) |
| Portable ZIP SHA-256 | `6F97D1A18D988463281F3D801C97B61B611781D10F344838824F3AE870DF9D7A` |
| Installer EXE | `FlowPilot-Setup-v3.2.3.exe` (`237,947,325` bytes / `226.92 MB`) |
| Installer SHA-256 | `7212066214B73F6DDDF070BE93B3A09D19132D86D70C24B34A0D03FD3D2E410A` |
| Packaged EXE | `dist/FlowPilot/FlowPilot.exe` (`16,829,128` bytes) |
| Packaged EXE SHA-256 | `E9696D06B22CF9370329AE082534AF69D32DAF04914FB4D9CBD3B87A5528E887` |
| Authenticode signing | `NotSigned` (`UNSIGNED_PILOT`). See [code signing](CODE_SIGNING.md). |
| Parakeet model | Not bundled; downloaded on request (731 MB, SHA-256 `4B50B6DD…F38795`). On the build laptop it is in `S:\ai-models\flowpilot-models`, linked from `.flowpilot\models`. |
| Observed verification | Frozen self-test passed. Paired against Handy 0.10.3 on 20 held-out clips: 20/20 delivered, p50 139/194 ms vs 269/273 ms ([comparison](../evaluation/OPEN_SOURCE_COMPARISON_2026-12-11.md)). The full gate ran at `d85d0be` (88/88), which adds only the warm-up and a benchmark-runner fix. Installed silently (exit 0); the installed exe hash matches. With the owner's config set to `parakeet-en`, the installed app loaded transcribe.cpp on Vulkan (318 MB working set, no CUDA libraries). |
| Still open | Manual 7-app trials, Wispr Flow head-to-head, code signing, PR approval. |

## Local build record: v3.2.3, Windows x64 (superseded 2026-12-11 rebuild at `e6215ba`)

| Item | Value |
| --- | --- |
| Target platform | Windows 10/11 x64 |
| Source | `feat/v323-runtime-fixes-and-release` at `e6215ba`: Office/Notepad focus fix, prompt-glossary echo removal, list-marker capitalization, early pre-decoding restored |
| Portable ZIP | `FlowPilot-v3.2.3-windows-x64.zip` (`287,551,316` bytes) |
| Portable ZIP SHA-256 | `AC110701FE831B02AFF31C13A5BCDFC01F5EB6013183AD9B90E264C8A0FE3698` |
| Installer EXE | `FlowPilot-Setup-v3.2.3.exe` (`231,934,905` bytes) |
| Installer SHA-256 | `2E1D73ABA3BBCC122250C04E3C2AC4B6291462DADC04E9E5694F446AF5634917` |
| Packaged EXE | `dist/FlowPilot/FlowPilot.exe` (`16,712,872` bytes) |
| Packaged EXE SHA-256 | `7DA2A8C07C8F4EF140AFF69966D94CE1BC9637B1D5B0DA1EFD8E417DE1A62791` |
| Authenticode signing | `NotSigned` (`UNSIGNED_PILOT`). See [code signing](CODE_SIGNING.md). |
| Observed verification | Frozen self-test passed. Benchmarked against Handy ([comparison](../evaluation/OPEN_SOURCE_COMPARISON_2026-12-11.md)). The `--require-all` desktop gate was stopped by low system memory after 5 of 86 suites (all 5 passed); it must be rerun before this build is installed. |
| Still open | Desktop gate rerun, install, manual 7-app trials, Wispr Flow head-to-head, code signing, PR approval. |

## Local build record: v3.2.3, Windows x64 (superseded 2026-12-11 rebuild at `672266b`, installed until `36e2b05`)

| Item | Value |
| --- | --- |
| Target platform | Windows 10/11 x64 |
| Source | `feat/v323-runtime-fixes-and-release` at `672266b`: console and mintty delivery fixes, GPU accuracy mode, local-model meeting summaries, cross-app harness safety |
| Portable ZIP | `FlowPilot-v3.2.3-windows-x64.zip` (`287,549,680` bytes, `554` members, `94` notice files, CRC passed) |
| Portable ZIP SHA-256 | `9069C431E4FC133706ED402273EDE3467C4D5F71AC5CFFC49763B582BDC34225` |
| Installer EXE | `FlowPilot-Setup-v3.2.3.exe` (`231,932,866` bytes) |
| Installer SHA-256 | `17ACAD144A26E0BFAF2B0FA1F0CAFBA42BBE8042FD5DDE615E79C4D1D5BEA190` |
| Packaged EXE | `dist/FlowPilot/FlowPilot.exe` (`16,710,954` bytes, `FileVersion` `3.2.3.0`) |
| Packaged EXE SHA-256 | `0C5522FD760D010AF069BB7F2B1CBFA62BDFED23FFEA3C5DCF1222DF7C822285` |
| Authenticode signing | `NotSigned` (`UNSIGNED_PILOT`). See [code signing](CODE_SIGNING.md). |
| GPU runtime | Not bundled. On the build laptop the frozen app loads it from `.flowpilot\cuda-runtime` in the user folder; the self-test ran base on CUDA (0.91 s). |
| Observed verification | Frozen `FlowPilot.exe --self-test` passed. Interactive `--require-all` desktop gate on the first run: **`86 total, 86 passed, 0 skipped, 0 failed`** (`288.89s`). |
| Still open | Manual 7-app check ([ledger](../testing/SEVEN_APP_CHECK_v3.2.3.md)), paired Wispr Flow run, code signing, PR approval. |

## Local build record: v3.2.3, Windows x64 (superseded 2026-12-10 rebuild at `af0c040`)

| Item | Value |
| --- | --- |
| Target platform | Windows 10/11 x64 |
| Source | `feat/v323-runtime-fixes-and-release` at `af0c040` (clean tree): STT checkpoint fixes, theme overlay with Corner Cat, repository cleanup, installer-packager argument fix |
| Portable ZIP | `FlowPilot-v3.2.3-windows-x64.zip` (`287,523,879` bytes, `554` members, `94` notice files, CRC passed) |
| Portable ZIP SHA-256 | `7F3DFB0C663CDEBD20CCCE3B2D0C36B67C3797616EBAAAD95E5F4B82D5B383E1` |
| Installer EXE | `FlowPilot-Setup-v3.2.3.exe` (`231,876,038` bytes / `221.13 MB`) |
| Installer SHA-256 | `9483454CCA3A4A749F42CC6CBAADAD81E720C33C575CF397EE55BB7C22266BA9` |
| Packaged EXE | `dist/FlowPilot/FlowPilot.exe` (`16,688,389` bytes, `FileVersion` `3.2.3.0`) |
| Packaged EXE SHA-256 | `CA5B4FD6C61D76F7FCCC6C9B5ED24452DC94B6B2BB3AAC5E52E7598908939B8E` |
| Authenticode signing | `NotSigned` (`UNSIGNED_PILOT`; no code-signing certificate on the build host). See [code signing](CODE_SIGNING.md). |
| Observed verification | Frozen `FlowPilot.exe --self-test` passed (0.77 s transcription). Interactive `--require-all` desktop gate: first run `81/83` (two Notepad delivery suites returned `SENT_UNVERIFIED` while the desktop was in active use); both suites passed on their own, and the rerun with a foreground recorder passed **`83 total, 83 passed, 0 skipped, 0 failed`** (`210.50s`). Installed over v3.1.1 with `/VERYSILENT`; the installed `FlowPilot.exe` hash matches the bundle above and reports `3.2.3.0`. |
| Still open | Manual 7-app check ([ledger](../testing/SEVEN_APP_CHECK_v3.2.3.md)), paired Wispr Flow run, code signing, PR approval. |

## Local build record: v3.2.3, Windows x64 (superseded 2026-11-30 rebuild)

| Item | Value |
| --- | --- |
| Target platform | Windows 10/11 x64 |
| Source base | `feat/v323-runtime-fixes-and-release` (`a19280f` + local paired benchmark runner + Steps 1–5 release-readiness upgrades + delayed-render `_safe_clipboard_copy_is_default()` seam fix & desktop runner mutex guard; rebuilt 2026-11-30 with PyInstaller 6.22.3 and Inno Setup 6, superseding prior `a19280f` builds archived in `scratch/archive_20261130_pre_clipboard_seam_fix/`, `scratch/archive_20261130_pre_upgrade/`, and `scratch/archive_1bd9337/`) |
| Portable ZIP | `FlowPilot-v3.2.3-windows-x64.zip` (`287,360,556` bytes, `550` members, `94` notice files, CRC passed) |
| Portable ZIP SHA-256 | `1D7E60AE72497C563DBB7185884828E781C5EB6820FDAD8D574DC5327B9E13AF` |
| Installer EXE | `FlowPilot-Setup-v3.2.3.exe` (`231,632,808` bytes / `220.90 MB`, `FileVersion` `3.2.3`, `ProductVersion` `3.2.3.0`) |
| Installer SHA-256 | `2DA8A8C53E5A1874BA3043C535217563B4421260AA142D1BE0816D7B00591FA` |
| Packaged EXE | `dist/FlowPilot/FlowPilot.exe` (`16,638,872` bytes / `15.87 MB`, `FileVersion` `3.2.3.0`, `ProductVersion` `3.2.3.0`) |
| Packaged EXE SHA-256 | `E05B02C7EFF4C9DD34BA67A7B0193CC4F2C79AA26FC2E010D82FD66491338F36` |
| Authenticode signing | `NotSigned` (`UNSIGNED_PILOT`; no `signtool.exe` or code-signing certificate present on build host) |
| Observed verification | Full interactive `Default`-desktop gate PASSED on this exact rebuilt bundle (`E05B02C7…`): `tests/run_all_tests.py --require-all` -> **`79 total, 79 passed, 0 skipped, 0 failed`** (`222.03s`, `2026-12-01 00:08:15`, `scratch/v323_interactive_gate_latest.log`). Live VB-Cable + Notepad benchmark (`scratch/paired_benchmarks/v323_vs_wispr_en10.json`, `2026-12-01 00:12:54`): FlowPilot `3.2.3.0` (bundled offline `base` CPU int8) achieved **`10/10` (100%) verified first-attempt delivery**, **`10/10` critical facts preserved**, **`769.85 ms` p50 / `1133.20 ms` p95** visible latency, **`17.82%` mean written WER**, **`384.71 MB` peak RSS**, and `10/10` foreground preserved. (Wispr Flow `1.6.1655.0`'s side of that paired run — `6/10` delivered — captured ambient room Tamil speech instead of `CABLE Output`, so the paired Wispr Flow comparison remains invalid until re-run via `-SkipGate` with Wispr Flow's mic verified on `CABLE Output`.) Other post-rebuild checks passed: `scripts/check_repository_consistency.py` (`79` suites, `0` errors), `desktop_app.py --self-test` (`0.66s`), `tests/test_standalone_binary_smoke.py` (`104.12 MB` RSS), and `tests/test_release_integrity_fixes.py`. Remaining public-release gates: clean paired Wispr Flow (`-SkipGate`) and optional Handy run, manual 7-app matrix, git commit/PR #20 approval, and Authenticode code signing. |

## Local build record: v3.2.3, Windows x64 (superseded 2026-11-15 rebuild at `1bd9337`)

| Item | Value |
| --- | --- |
| Target platform | Windows 10/11 x64 |
| Source base | `feat/v323-runtime-fixes-and-release` at `1bd9337` (clean working tree; rebuilt 2026-11-15 with PyInstaller 6.22.3 and Inno Setup 6, superseding the earlier `a86b722` build bytes) |
| Portable ZIP | `FlowPilot-v3.2.3-windows-x64.zip` (`287,417,879` bytes, `551` members, `94` notice files, CRC passed) |
| Portable ZIP SHA-256 | `7FDE6AA58DD6054197AB9E815021C2C938FD6942D1778EC6E92C7828C72DE8E7` |
| Installer EXE | `FlowPilot-Setup-v3.2.3.exe` (`231,790,412` bytes / `221.05 MB`, `FileVersion` `3.2.3`, `ProductVersion` `3.2.3.0`) |
| Installer SHA-256 | `65C61C3B5DBC84DF4F845379B4836E3507A8F735CA80D783F50E783FB2B73127` |
| Packaged EXE | `dist/FlowPilot/FlowPilot.exe` (`16,571,256` bytes, `FileVersion` `3.2.3.0`, `ProductVersion` `3.2.3.0`) |
| Packaged EXE SHA-256 | `1492C507B0E3BF1E23ED6C3FB1A4C1DF0F198BBA2771BC87E45B2CD2FD9BC663` |
| Authenticode signing | `NotSigned` (`UNSIGNED_PILOT`; no `signtool.exe` or code-signing certificate present on build host) |
| Observed verification | At `1bd9337` on an interactive `Default` desktop with the rebuilt bundle present: `tests/run_all_tests.py --require-all`: `74` passed, `0` skipped, `0` failed in `248.91s` ([2026-11-15-v323-1bd9337-desktop-gate.json](../reviews/evidence/2026-11-15-v323-1bd9337-desktop-gate.json)); hosted CI run `43720284097` on the same commit concluded `success`. The manual application matrix and signing remain outstanding. Earlier runs on `a86b722` ([audit](../reviews/evidence/2026-11-14-v323-audit.json)) and `ce59ddc` ([gate](../reviews/evidence/2026-11-15-v323-branch-desktop-gate.json)) describe superseded trees and binaries. |

## Local build record: v3.2.2, Windows x64 (unpublished)

**Local Global Hotkey & Recovery Ergonomics Build (2026-11-04).** Built locally with PyInstaller 6.22.3, Inno Setup 6.7.3, and Python 3.11.15 in a clean virtual environment created strictly from requirements.txt. FlowPilot v3.2.2 introduces global `Ctrl+Alt+V` "Paste Last" shortcut registration across HotkeyService, FlowOrchestrator, and Desktop App (Wispr Flow, Hex, and Raycast ergonomics parity); preserves `Alt+Shift+Z` as a fully functional alias; registers `Ctrl+Alt+V` and `Ctrl+Alt+L` in RESERVED_FLOWPILOT_SHORTCUTS to prevent collision with custom dictation triggers; unifies recovery action tray notifications (`Confirmed Inserted` vs `Sent (Unverified)`) across both physical keyboard triggers and tray menu clicks; and updates all desktop tooltips and settings documentation.

| Item | Measured value |
|---|---|
| Installer Executable | dist/FlowPilot-Setup-v3.2.2.exe |
| Installer size | 231,527,549 bytes (220.80 MB) |
| Installer SHA-256 | 60517D23E767C48A926CC13639AD0C8D5ED0EEE0991DDA1DFD6D9732C1C57778 |
| Archive | dist/FlowPilot-v3.2.2-windows-x64.zip |
| Archive size | 287,280,230 bytes (273.97 MB) |
| Archive SHA-256 | 6E296D11716CACB92A86829E17111E23C3F2F0FC282733E4EAB06218C23B71FF |
| Embedded executable | FlowPilot.exe, 16,553,152 bytes (15.79 MB) |
| Embedded executable SHA-256 | 0F8E624BCBABFFCB86F52FD1FC1BB708910074F5EEF1685F803E95EB6E8040F4 |
| Archive integrity | 550 members, CRC passed; zero extraneous packages (scipy, cryptography, aiohttp, aioquic); embedded executable hash matched the tested bundle |
| License notices | 94 files under licenses/ (including AI4Bharat-IndicConformer-LICENSE.txt) in both the ZIP and the installer |
| PE Version Stamp | FileVersion: 3.2.2.0, ProductVersion: 3.2.2.0, CompanyName: FlowPilot Open Source, FileDescription: FlowPilot Voice Intelligence |
| Authenticode | NotSigned (Unsigned package; Windows SmartScreen advisory applies until production EV/OV certificate promotion) |
| Local automated audit | Headless audit across 69 suites: 64 passed, 5 honest interactive-desktop skips, 0 failed; full hotkey resolution and recovery feedback verified |

## Local build record: v3.2.1, Windows x64 (unpublished)

**Local Single-Instance IPC & UX Parity Build (2026-11-04).** Built locally with PyInstaller 6.22.3, Inno Setup 6.7.3, and Python 3.11.15 in a clean virtual environment created strictly from requirements.txt. FlowPilot v3.2.1 resolves single-instance window restoration and activation: secondary application invocations cleanly signal the running instance via native QLocalServer named pipe IPC with Windows AllowSetForegroundWindow foreground granting and exit 0 in <15 ms without modal popups or hotkey registration collisions (Win32 Error 1409); tray icon single-click and double-click reliably unhide and restore the Dashboard window rather than toggling the microphone; closing the Dashboard window cleanly minimizes to tray without terminating background dictation; and WritingIntelligence canonicalizes spoken tech terms (e.g., spoken 'EXC file' -> '.exe file', 'task manager' -> 'Task Manager', 'Whisper flow' -> 'Wispr Flow', 'fail to register' -> 'failed to register', and spoken 'dot exe/py/json' -> '.exe/.py/.json').

| Item | Measured value |
|---|---|
| Installer Executable | dist/FlowPilot-Setup-v3.2.1.exe |
| Installer size | 231,553,077 bytes (220.83 MB) |
| Installer SHA-256 | EF6970D17677AAA6BB5019EFE84D8FB99F9E296956B208460EAEE133B4EAD2F7 |
| Archive | dist/FlowPilot-v3.2.1-windows-x64.zip |
| Archive size | 287,279,836 bytes (273.97 MB) |
| Archive SHA-256 | D1E06A7C3F847D09421715B5CB77F8778333EBF42FB0E45A6124BF1E058A8252 |
| Embedded executable | FlowPilot.exe, 16,553,260 bytes (15.79 MB) |
| Embedded executable SHA-256 | 9DDE00CDAA3D2B36C8622AB7A51D55CA5658D82783234A7367179E236D68A3B9 |
| Archive integrity | 550 members, CRC passed; zero extraneous packages (scipy, cryptography, aiohttp, aioquic); embedded executable hash matched the tested bundle |
| License notices | 94 files under licenses/ (including AI4Bharat-IndicConformer-LICENSE.txt) in both the ZIP and the installer |
| PE Version Stamp | FileVersion: 3.2.1.0, ProductVersion: 3.2.1.0, CompanyName: FlowPilot Open Source, FileDescription: FlowPilot Voice Intelligence |
| Authenticode | NotSigned (Unsigned package; Windows SmartScreen advisory applies until production EV/OV certificate promotion) |
| Local automated audit | Headless audit across 68 suites: 63 passed, 5 honest interactive-desktop skips, 0 failed; standalone binary smoke passed; test_single_instance_ipc passed 100% |

## Local build record: v3.2.0, Windows x64 (unpublished)

**Production GA Leapfrog Release package (2026-11-04).** Built locally with PyInstaller 6.22.3, Inno Setup 6.7.3, and Python 3.11.15 in a clean virtual environment created strictly from requirements.txt. FlowPilot v3.2.0 incorporates the full Wispr-Flow competitive leapfrog tranche: adaptive 0.85s speech-onset pre-roll with 0.35s quiet-room floor (lowering onset WER from 22.3% to 13.5%), 95-tap Blackman-windowed sinc FIR anti-aliasing resampling (>50 dB stopband rejection, reducing 48 kHz WASAPI noise-aliasing penalty from +44.7% to +14.7%), exact CTC prefix beam search with log-space blank/non-blank path recombination and lexical biasing (improving Mozilla Common Voice Tamil CER from 4.44% to 3.97%), pause-anchored streaming prefix pre-decoding (cutting post-stop P95 latency by ~300 ms and multi-clause WER to 12.5%), active-window context symbol harvesting and spoken CamelCase symbol restoration, full `scratch that` and Polish `nie czekaj` / `czekaj` / `przepraszam` self-corrections with zero FactGuard rollbacks (100% pass rate), Windows clipboard history/cloud sync exclusion flags (`CanIncludeInClipboardHistory` and `CanUploadToCloudStore` zeroed), hardware scan-code mapping for terminal pastes, and user-scriptable Python transforms in `~/.flowpilot/transforms.py`.

| Item | Measured value |
|---|---|
| Installer Executable | dist/FlowPilot-Setup-v3.2.0.exe |
| Installer size | 231,560,647 bytes (220.83 MB) |
| Installer SHA-256 | 316D777286B5D601F458D9FB1B1D309D911C15067E9606C85E02268AF53B3D56 |
| Archive | dist/FlowPilot-v3.2.0-windows-x64.zip |
| Archive size | 287,277,767 bytes (273.97 MB) |
| Archive SHA-256 | 2CF30D92CC7F792681D708F710809CB893674D9FECD8BB8BBF835DB2729C0A65 |
| Embedded executable | FlowPilot.exe, 16,551,324 bytes (15.78 MB) |
| Embedded executable SHA-256 | D7439559D794F8EE916EB2A3776AB30B786448C0C1F39D64F112160EF758BC5F |
| Archive integrity | 550 members, CRC passed; zero extraneous packages (scipy, cryptography, aiohttp, aioquic); embedded executable hash matched the tested bundle |
| License notices | 94 files under licenses/ (including AI4Bharat-IndicConformer-LICENSE.txt) in both the ZIP and the installer |
| PE Version Stamp | FileVersion: 3.2.0.0, ProductVersion: 3.2.0.0, CompanyName: FlowPilot Open Source, FileDescription: FlowPilot Voice Intelligence |
| Authenticode | NotSigned (Unsigned package; Windows SmartScreen advisory applies until production EV/OV certificate promotion) |
| Local automated audit | Headless audit across 68 suites: 63 passed, 5 honest interactive-desktop skips, 0 failed; standalone binary smoke passed; npm test full-stack REST + WebSocket passed |

## General Availability release: v3.1.3, Windows x64

**Production GA Maintenance Release package (2026-11-04).** Built locally with PyInstaller 6.22.3, Inno Setup 6, and Python 3.11.15 in a clean virtual environment created strictly from 
equirements.txt. FlowPilot v3.1.3 wires 1-click SHA-256-verified UI model provisioning in Settings and the first-run Setup Wizard for AI4Bharat IndicConformer Tamil Specialist (131 MB on-demand from models-v1) and Whisper Small (461 MB on-demand for Polish and Indic languages), resolves ~/.flowpilot/models/indicconformer-{lang} in frozen FlowPilot.exe installations, upgrades OnnxASRHarness to NVIDIA NeMo's exact Slaney mel frontend + CTC subword lateral geminate boundary repair (reducing Mozilla Common Voice Tamil WER to 18.5% / 4.4% CER and casual conversational Tanglish WER to 42.4%), replaces optional scipy resampling with pure-NumPy resampling, isolates live Notepad test fixtures from user sessions, and provisions CI specialist models post-bundle.

| Item | Measured value |
|---|---|
| Installer Executable | dist/FlowPilot-Setup-v3.1.3.exe |
| Installer size | 231,522,941 bytes (220.80 MB) |
| Installer SHA-256 | 8930E37FDCF55854AAF22FA9885F43779219DDB379BBB7798E7A498125C3632E |
| Archive | dist/FlowPilot-v3.1.3-windows-x64.zip |
| Archive size | 287,257,747 bytes (273.95 MB) |
| Archive SHA-256 | 4A17A2CEC7494C1AC2D1AADE42F4580666F89C12DCBF1F95ABF40950AB8180C3 |
| Embedded executable | FlowPilot.exe, 16,530,617 bytes (15.76 MB) |
| Embedded executable SHA-256 | 9FD1BE7004C7A7D4D8C35CE1262C5A4F490E4EC0192FD02C2041901B560ED476 |
| Archive integrity | 550 members, CRC passed; zero extraneous packages (scipy, cryptography, iohttp, ioquic); embedded executable hash matched the tested bundle |
| License notices | 94 files under licenses/ (including AI4Bharat-IndicConformer-LICENSE.txt) in both the ZIP and the installer |
| PE Version Stamp | FileVersion: 3.1.3.0, ProductVersion: 3.1.3.0, CompanyName: FlowPilot Open Source, FileDescription: FlowPilot Voice Intelligence |
| Authenticode | NotSigned (Unsigned package; Windows SmartScreen advisory applies until production EV/OV certificate promotion) |
| Local automated audit | Headless audit across 67 suites: 62 passed, 5 honest interactive-desktop skips, 0 failed (202.97 s); standalone binary smoke passed at 90.95 MB resident RAM; 
pm test full-stack REST + WebSocket passed |

## General Availability release: v3.1.0, Windows x64

**Production GA Release package (post-fix rebuild, 2026-11-02 05:53).** Built locally with PyInstaller 6.22.3, Inno Setup 6.7.3, and Python 3.11.15 in a clean virtual environment created from `requirements.txt` only. The earlier 05:17 build was made in an environment with unrelated packages (scipy, cryptography, aiohttp, aioquic and others) and is superseded; it did not include the update-check threading fix or the installer license notices. FlowPilot v3.1.0 GA delivers a fully offline, zero-cloud-egress desktop dictation platform for Windows 10/11 x64. Incorporates streamlined base-only distribution (<250 MB installer footprint), asynchronous GitHub Releases update notifications with 24-hour throttling and zero cloud egress during dictation, automatic fallback for unprovisioned models, stamped Windows PE version metadata (3.1.0.0), terminal-agnostic console injection, lock-screen session detection, and 63 automated audit test suites.

| Item | Measured value |
|---|---|
| Installer Executable | `dist/FlowPilot-Setup-v3.1.0.exe` |
| Installer size | 231,719,502 bytes (220.98 MB) |
| Installer SHA-256 | `823D8C526E6FE412A404C4C16B3D8BE07B6DB4D132687FA74F6AC6EE047B451E` |
| Archive | `dist/FlowPilot-v3.1.0-windows-x64.zip` |
| Archive size | 287,320,231 bytes (274.01 MB) |
| Archive SHA-256 | `91A410F1ABADE1D0CA3AFE812ACB23196B0F59687AC16B85D02A3F85F007BE40` |
| Embedded executable | `FlowPilot.exe`, 16,494,567 bytes (15.73 MB) |
| Embedded executable SHA-256 | `BD8536EAD63DB13A05F16CFA7757298A5B69340A33CDFA996251A80D7823A88A` |
| Archive integrity | 549 members, CRC passed; embedded executable hash matched the tested bundle |
| License notices | 93 files under `licenses/` in both the ZIP and (from this build) the installer |
| PE Version Stamp | `FileVersion: 3.1.0.0`, `ProductVersion: 3.1.0.0`, `CompanyName: FlowPilot Open Source`, `FileDescription: FlowPilot Voice Intelligence` |
| Authenticode | `NotSigned` (Unsigned pilot/GA package; Windows SmartScreen advisory applies until production EV/OV certificate promotion) |
| Local automated audit | Interactive Windows 11 desktop, post-fix source: 63 total, 62 passed, 0 skipped, 1 failed (191 s); the failure was the timing-sensitive delivery-observer suite, which then passed 12/12 re-runs |
| Offline packaged self test | `%LOCALAPPDATA%\Programs\FlowPilot\FlowPilot.exe --self-test` exited `0`; SAPI fixture transcribed as "FlowPilot offline dictation verified." in 0.76 s (bundle self-test, 2026-11-02) |

## Pilot release candidate: v3.1.0-RC11, Windows x64

**Candidate prerelease package.** Built locally with PyInstaller 6.22.3 and Python 3.11.15. RC11 brings the FlowPilot whole-product implementation to full end-to-end operational parity, incorporating Caret-Aware Context Formatting with Win32 EM_GETSEL and UIA IUIAutomationTextPattern integration, Automatic Correction Learning with atomic disk persistence (`corrections.json`) and UI suggestion cards in DictionaryView, Background Idle Model Memory Unloader releasing 1.0–2.0 GB RAM after idle timeouts with zero-cost reacquisition, Two-Track Meeting Audio Separation with acoustic bleed suppression, and Synthetic Modifier Safety Gate (`FLOWPILOT_SYNTHETIC_EXTRA_INFO = 0x46504C54`).

| Item | Measured value |
|---|---|
| Archive | `dist/FlowPilot-v3.1.0-RC11-windows-x64.zip` |
| Archive size | 772,587,918 bytes |
| Archive SHA-256 | `9DC4F8A2AD4402708B1EF013CA777E076F7646D2F98CF34706E07E482E28C6EF` |
| Embedded executable | `FlowPilot.exe`, 26,661,042 bytes |
| Embedded executable SHA-256 | `D3C94C99A9AE73AA67F37389AE583A75ED0622F36F483FF4239129572F294EEA` |
| Archive integrity | 1,298 members, CRC passed; embedded executable hash matched the tested bundle |
| License notices | 93 files under `licenses/` |
| Authenticode | `NotSigned`, unsigned pilot candidate only |
| Live wiring proof | 5 passed, 0 failed across 5 proofs in [`tests/live_feature_wiring_proof.py`](../../tests/live_feature_wiring_proof.py) |
| Local automated audit | 55 passed, 5 honest interactive-desktop skips, 0 failed across 60 suites in 114.14 s |
| Packaged smoke | Named mutex, duplicate instance handling, bundled model and Silero assets, and clean termination passed with 110.46 MB resident RAM (`tests/test_standalone_binary_smoke.py`) |
| Offline packaged self test | `dist\FlowPilot\FlowPilot.exe --self-test` exited `0` with SAPI speech synthesis fixture verified in 1.29 s |

## Pilot release candidate: v3.1.0-RC10, Windows x64

**Candidate prerelease package.** Built locally from clean committed source `251e0f9` with PyInstaller 6.22.3 and Python 3.11.15. RC10 incorporates the local SLM text repair sandbox and Three-Tier Guard Protocol (Spec 0004) with FactGuard entity veto and SpanDiffEditor CPU optimization, opt-in via `local_text_repair_enabled` (default: `False`). Includes empirical real-voice benchmark on 40 Common Voice clips and verified live human speech gate receipt (3/5 active disfluency repairs, 0 fact leaks, all under 145 ms; [`LOCAL_SLM_LIVE_HUMAN_SPEECH_RECEIPT.json`](../evaluation/LOCAL_SLM_LIVE_HUMAN_SPEECH_RECEIPT.json)). RC9 remains immutable.

| Item | Measured value |
|---|---|
| Source commit | `251e0f9` (`master`) |
| Archive | `dist/FlowPilot-v3.1.0-RC10-win64.zip` |
| Archive size | 772,565,177 bytes |
| Archive SHA-256 | `9277468F859C36E2F58CD11FB38795537E83B2FE193E3F73EC0827B0F76EF51F` |
| Embedded executable | `FlowPilot.exe`, 26,636,275 bytes |
| Embedded executable SHA-256 | `6D00D6982C1CF21553495E7F429CA34967A649CECCE17E957C4FE1BDCD05ED9A` |
| Archive integrity | 1,298 members, CRC passed; embedded executable hash matched the tested bundle |
| License notices | 93 files under `licenses/` |
| Authenticode | `NotSigned`, unsigned pilot candidate only |
| Physical 3.5mm WASAPI hot-plug gate | `PASSED` (verified on `Microphone (Realtek(R) Audio) [Windows WASAPI]`, index 25, `analog_jack_hd_audio_endpoint`) |
| Local automated audit (`exebox` desktop) | 55 passed, 5 honest interactive-desktop skips, 0 failed across 60 suites in 115.32 s |
| Local SLM repair unit suite | 23 passed, 0 failed across 23 tests in 1.23 s (`tests/test_local_text_repair.py`) |
| Packaged smoke | Named mutex, duplicate instance handling, bundled model and Silero assets, and clean termination passed with zero source-timestamp warnings (`tests/test_standalone_binary_smoke.py` and `tests/test_release_integrity_fixes.py`) |
| Offline packaged self test | `dist\FlowPilot\FlowPilot.exe --self-test` exited `0` |
| Offline ZIP extraction self test | Extracted executable transcribed the SAPI fixture, exited `0`, and left isolated empty model cache empty |
| Full stack | `npm test` passed REST and WebSocket lifecycle |
| Live human speech gate | `PASSED` (3/5 measurable repairs, P50 122.1 ms <= 400 ms, 0 fact leaks; receipt: `docs/evaluation/LOCAL_SLM_LIVE_HUMAN_SPEECH_RECEIPT.json`) |

## Pilot release candidate: v3.1.0-RC9, Windows x64

**Published as an [unsigned pilot prerelease](https://github.com/abishekvr0910/flowpilot/releases/tag/v3.1.0-RC9).** Built locally from clean committed source `00fff03` with PyInstaller 6.22.3 and Python 3.11.15. RC9 incorporates PortAudio hot-plug re-enumeration (`refresh_audio_devices()`), pre-roll stream stall verification (`has_healthy_hot_stream()`), worker-thread Win32 COM initialization (`CoInitializeEx`) and stereo-to-mono downmix for Windows WASAPI endpoints, and the verified physical 3.5mm Realtek WASAPI hot-plug unplug/reconnect gate ([`PHYSICAL_USB_UNPLUG_RECEIPT_20261027_000556.md`](../testing/PHYSICAL_USB_UNPLUG_RECEIPT_20261027_000556.md), `analog_jack_hd_audio_endpoint`, `is_usb_bus_device=false`). Dedicated USB PnP bus audio device (`USB\VID_...`) hot-plug confirmation remains part of pilot hardware testing. The local text repair prototype (`feature/local-slm-repair-sandbox`) remains strictly isolated outside `master` and RC9.

| Item | Measured value |
|---|---|
| Source commit | `00fff03` (`master`) |
| Archive | `dist/FlowPilot-v3.1.0-RC9-win64.zip` |
| Archive size | 770,719,087 bytes |
| Archive SHA-256 | `B53368E076726D8CF860F4D2EC725040659C16A456A8297727E5F9FA7597E829` |
| Embedded executable | `FlowPilot.exe`, 24,926,036 bytes |
| Embedded executable SHA-256 | `EE91EDDC93CAD1A3A63DAE24218DD7D740008AE548E5F24AC05E616CC90DF217` |
| Archive integrity | 1,297 members, CRC passed; embedded executable hash matched the tested bundle |
| License notices | 93 files under `licenses/` |
| Authenticode | `NotSigned`, unsigned pilot candidate only |
| Physical 3.5mm WASAPI hot-plug gate | `PASSED` (`Verification Mode: PHYSICAL` on `Microphone (Realtek(R) Audio) [Windows WASAPI]`, index 25, `analog_jack_hd_audio_endpoint`, `is_usb_bus_device=false`; `2.015 s` stall-to-detection `<= 2.5 s` SLA; SHA-256 integrity digest `080F72FBF841FD6CF75513854B6DADDA295AC12986A08933B90F3E493A899890`; external USB bus `USB\VID_...` hot-plug pending) |
| Local automated audit (`exebox` desktop) | 54 passed, 5 honest interactive-desktop skips, 0 failed across 59 suites in 138.15 s (complete 59/59 `--require-all` requires execution from the Windows `Default` interactive desktop) |
| Packaged smoke | Named mutex, duplicate instance handling, bundled model and Silero assets, and clean termination passed with zero source-timestamp warnings (`tests/test_standalone_binary_smoke.py` and `tests/test_release_integrity_fixes.py`) |
| Offline packaged self test | `dist\FlowPilot\FlowPilot.exe --self-test` exited `0` |
| Full stack | `npm test` passed REST and WebSocket lifecycle |

## Pilot release candidate: v3.1.0-RC8, Windows x64

**Published as an [unsigned pilot prerelease](https://github.com/abishekvr0910/flowpilot/releases/tag/v3.1.0-RC8).** The executable was built from application source commit `b48128c` with PyInstaller 6.22.3 and Python 3.11.15. The archive includes the release neutral README from commit `c85e680`; the release tag points to `6527025`. RC8 fixes a reproduced Windows Terminal `Shift+Insert` delivery failure by using guarded Unicode input for verified console window classes, bounds local Whisper decoding, and marks Hindi, Tamil, and Malayalam experimental after a [30-clip real speech diagnostic](../evaluation/EN_HI_TA_ML_REAL_VOICE_BASELINE_2026-10-26.md). RC7 is superseded for pilot testing.

| Item | Measured value |
|---|---|
| Archive | `dist/FlowPilot-v3.1.0-RC8-win64.zip` |
| Archive size | 770,715,767 bytes |
| Archive SHA-256 | `2DFB83BCC98068389E6962FCC7A0A25131C90F7D546B8CD3ABDBC6E54A43F69F` |
| Embedded executable | `FlowPilot.exe`, 24,924,132 bytes |
| Embedded executable SHA-256 | `67C93341837DBD2D317633DC3B2AAA15136A76BB0C887D019F0EC6AFD23FF156` |
| Archive integrity | 1,297 members, CRC passed; extracted executable hash matched the tested bundle |
| License notices | 93 files under `licenses/` |
| Authenticode | `NotSigned`, unsigned pilot only |
| Strict interactive audit | 59 passed, 0 skipped, 0 failed in 136.69 s on the new bundle |
| Hosted CI | [Run 40348691736](https://github.com/abishekvr0910/flowpilot/actions/runs/40348691736) passed on `6527025`: 50 passed, 9 honest hardware or desktop skips, 0 failed; Node, packaged smoke, and CI archive steps passed |
| Repeated physical delivery | 10/10 final document confirmations each in Notepad, Windows Terminal Command Prompt, and Qt editor; [bounded log](../testing/RC8_TERMINAL_DELIVERY_2026-10-26.md) |
| Packaged smoke | Named mutex, duplicate instance handling, bundled model and Silero assets, and clean termination passed |
| Offline ZIP extraction self test | Extracted executable transcribed the SAPI fixture, exited 0, and left isolated empty model cache empty |
| Full stack | `npm test` passed REST and WebSocket lifecycle |

The 30 Common Voice clips revealed severe Hindi, Tamil, and Malayalam recognition errors with the bundled models, even after the decoder latency repair. These languages are explicitly experimental. No paired Wispr Flow trial, broad paste reliability percentage, publisher signing, or general release approval is claimed from these checks.
GitHub reports the uploaded RC8 asset as 770,715,767 bytes with digest `sha256:2dfb83bcc98068389e6962fcc7a0a25131c90f7d546b8cd3abdbc6e54a43f69f`, matching the local archive. The CI runner generated a separate ZIP with different bytes; it is not the published asset.

## Pilot release candidate: v3.1.0-RC7, Windows x64

The application binary was built from committed source at `c47bfb6`. The later test-only commit `85baccd` declares a virtual microphone in the pre-roll test, so hosted CI does not depend on physical audio hardware. RC7 removes the recorder's CI-only synthetic audio fallback: a failed stream now raises, and an empty capture returns no WAV. The unsigned archive was published as a [pilot prerelease](https://github.com/abishekvr0910/flowpilot/releases/tag/v3.1.0-RC7) after [hosted CI passed](https://github.com/abishekvr0910/flowpilot/actions/runs/40297008381) on tagged master commit `2935e1b`. The earlier RC6 package is superseded and must not be distributed.

| Item | Measured value |
|---|---|
| Archive | `dist/FlowPilot-v3.1.0-RC7-win64.zip` |
| Archive size | 770,715,805 bytes |
| Archive SHA-256 | `005B15F0777266EB0F8BA242F637D3827555279EF22063FA15AC24624B9DCABF` |
| Embedded executable | `FlowPilot.exe`, 24,923,496 bytes |
| Embedded executable SHA-256 | `92A0F62B509DC49CB1DD6D4C7CFCCD3FE2A9DEF13D01A08A41025674F568BA7B` |
| Archive integrity | 1,297 members, CRC passed; embedded executable hash matches the smoke tested file |
| License notices | 93 files under `licenses/` |
| Authenticode | `NotSigned`, pilot only |
| Local automated audit | 54 passed, 5 honest physical desktop skips, 0 failed across 59 suites in 133.23 s with CI environment flags |
| Packaged smoke | Named mutex, duplicate instance handling, bundled model and Silero assets, and clean termination passed on the RC7 executable |
| Offline packaged self test | Bundled base model transcribed the SAPI fixture; exit 0 with an empty isolated Hugging Face cache and offline flags |

The five skipped local suites were not counted as passes. The package test does not establish real speaker accuracy or broad paste reliability. The published ZIP's GitHub asset digest matches the archive SHA-256 above.

## Pilot release candidate: v3.1.0-RC6, Windows x64

**Superseded. Do not distribute this package.** Application code was built from `74c00e5`; packaging used the same code and the release neutral README committed at `c77bae7`. Hosted CI on the RC6 merge commit [failed](https://github.com/abishekvr0910/flowpilot/actions/runs/40268460008) in the API test. Further review found a CI-only synthetic audio fallback. RC7 contains the corrections. The executable is unsigned.

| Item | Measured value |
|---|---|
| Archive | `dist/FlowPilot-v3.1.0-RC6-win64.zip` |
| Archive size | 770,717,389 bytes |
| Archive SHA-256 | `7AEF6EAA9DE42454CDA7E8606E54B540C117502DDD604B178D26DCCC0DAD6D68` |
| Embedded executable | `FlowPilot.exe`, 24,924,752 bytes |
| Embedded executable SHA-256 | `39551B718BFBEB02C1D08AAD3F931F7295D4F9F2F9296D07BDE2E7AD18781487` |
| Archive integrity | 1,297 members, CRC passed; embedded executable hash matches the smoke tested file |
| License notices | 93 files under `licenses/` |
| Authenticode | `NotSigned`, pilot only |
| Local automated audit | 54 passed, 5 honest physical desktop skips, 0 failed across 59 suites in 121.75 s |
| Full stack Node integration | `npm test` passed |
| Packaged smoke | Named mutex, duplicate instance handling, bundled model and Silero assets, and clean termination passed |
| Offline packaged self test | Bundled base model transcribed the SAPI fixture; exit 0 with an empty isolated Hugging Face cache and offline flags |

The changed direct Unicode fallback, model download lifecycle, and signing failures have focused automated tests. The five skipped physical desktop suites were not counted as passes. The archive filename scan found no `wispr_renderer`, `wispr_bridge`, `flow.sqlite`, `access_token`, `.env`, or `private/` entries. This does not prove byte level rights clearance, whole process network isolation, real speaker accuracy, or broad paste reliability. See the [review](../reviews/2026-10-26-ad3dce9-release-review.md).

## Release candidate: v3.1.0-RC5, Windows x64

The application source was integrated and committed at `4b7bbca` after peer review of `feature/reviewed-v310`. RC5 includes generation counters for session-isolated dictation recovery, dashboard de-duplication, truthful model detection and guidance in settings/wizard, full model license notices (OpenAI Whisper MIT and Silero VAD MIT), and fail-closed Authenticode packaging.

| Item | Measured value |
|---|---|
| Archive | `dist/FlowPilot-v3.1.0-RC5-win64.zip` |
| Archive size | 770,701,235 bytes |
| Archive SHA-256 | `8B57F3C74EB05874AE2C5839767567A33DBF2613E9873ECB4E6950AD6B276713` |
| Archive checksum file | `dist/FlowPilot-v3.1.0-RC5-win64.zip.sha256` |
| Embedded executable | `FlowPilot.exe`, 24,908,667 bytes |
| Embedded SHA-256 | `AEB7F817B7E2482A18EE52123C3F1F24327D9779F9D79A2139E8FDAC32C5145C` |
| Bundled assets | Faster-Whisper base and small models; Silero VAD v5 ONNX assets |
| License notices | 93 license notices under `licenses/` included |
| Signing | `NotSigned` developer candidate (Authenticode signing pending corporate certificate) |
| Local automated audit | **53 passed, 5 skipped (hardware/physical desktop), 0 failed** in 176.34 s across all 58 audit suites (`python -X utf8 tests/run_all_tests.py`) |
| Standalone smoke | Passed on packaged candidate (`tests/test_standalone_binary_smoke.py`) |
| Dictation recovery tests | Passed (`tests/test_recovery_feedback.py`) |
| Release integrity guards | Passed (`tests/test_release_integrity_fixes.py`) |

## Validation candidate: v3.1.0-RC4, Windows x64

The application source was fixed at `2710397`. The RC4 package was rebuilt from committed source at `2baa2f9`, which excludes unused Qt Virtual Keyboard and PDF modules and adds an archive notice set. The executable below passed packaged smoke and offline self-test. Hosted CI [run 40116350311](https://github.com/abishekvr0910/flowpilot/actions/runs/40116350311) passed on `2baa2f9`. An initial strict run against the exact rebuilt executable passed 55 suites and failed one physical Notepad focus suite. After a test-only change at `b4fe12c` removed synthetic microphone fallback and added focus diagnostics, the targeted 18-scenario suite passed; a full interactive rerun against the **same executable bytes** passed 56 suites with no skips or failures. The earlier failure remains recorded in the local `scratch/rc4-final-strict.log`. This repeat establishes one clean run, not a reliability rate.

| Item | Measured value |
|---|---|
| Archive | `dist/FlowPilot-v3.1.0-RC4-win64.zip` (byte-for-byte copy of the verified archive under `dist/RC4-final-2baa2f9/`) |
| Archive size | 770,634,494 bytes |
| Archive SHA-256 | `55918EB873499001A34E85F6F636DB701D4F5937B340C3A051BAC332DB8F8C88` |
| Unpacked application | `dist/RC4-final-2baa2f9/FlowPilot/`, 1,106,528,102 bytes across 1,199 files |
| Executable | `FlowPilot.exe`, 24,894,766 bytes |
| Executable SHA-256 | `4655DB97D46AC7DA795AF4DDF2228901CB816CF8E8DC829CC1D0BD4CE3EED225` |
| Bundled assets | Faster-Whisper base and small; Silero VAD ONNX encoder and decoder |
| Signing | `NotSigned` by Windows Authenticode inspection |
| Local strict gate | Initial final-executable run: 55 passed, 0 skipped, 1 failed (Notepad focus unavailable). Exact-executable rerun: **56 passed, 0 skipped, 0 failed in 133.93 s** with `--require-all`; targeted 18-scenario retry also passed. |
| Hosted Windows CI | [Run 40116350311](https://github.com/abishekvr0910/flowpilot/actions/runs/40116350311) on packaging commit `2baa2f9` and [run 40116943044](https://github.com/abishekvr0910/flowpilot/actions/runs/40116943044) on test-only commit `b4fe12c`: each 47 passed, 9 honest hardware/desktop skips, 0 failed; Node integration and packaged smoke passed |
| Node integration | `npm test` passed local REST and WebSocket lifecycle checks |
| Packaged smoke | Named mutex, duplicate launch, bundled asset presence, isolated profile and process termination passed |
| Offline self-test | Bundled base model recognized the SAPI fixture with offline flags and an empty Hugging Face cache; exit 0, cache remained empty |
| Archive integrity | All 1,296 members passed CRC; embedded executable SHA-256 matches the disk file |

The ZIP includes `LICENSE`, `THIRD_PARTY_LICENSES.md`, `PRIVACY.md`, `README.md`, and 93 files under `licenses/` at its root. The unused Qt Virtual Keyboard and Qt PDF binaries are absent. A member-name scan found no `wispr_renderer`, `wispr_bridge`, `flow.sqlite`, `access_token`, `.env`, or `private/` path. These checks do not constitute a complete rights audit or whole-process network capture. The local build used Python 3.11.15, PyInstaller 6.22.3 and PySide6 6.12.0; hosted CI uses Python 3.12 and builds independently. The verified executable is inside this ZIP and under `dist/RC4-final-2baa2f9/FlowPilot/`; an older `dist/FlowPilot/` tree may remain while its process is running and is not the RC4 test target.

RC4 remains a pilot prerelease candidate. Physical microphone disconnect and reconnect behavior, real-speaker language quality, paired competitor trials, publisher signing, and broader pilot reliability remain open. The prior RC3 and RC2 hashes below are historical and must not be applied to this archive.

## Historical local candidate: v3.1.0-RC3, Windows x64

The RC3 candidate used the exact executable that passed the five live
companion checks after source repair commit `681363e`. It occupied the
unpacked app at `dist/FlowPilot/` at the time. The RC2 archive below is
historical evidence and must not be described with RC3 hashes.

| Item | Measured value |
|---|---|
| Archive | `dist/FlowPilot-v3.1.0-RC3-win64.zip` |
| Archive size | 772,950,120 bytes |
| Archive SHA-256 | `FEB13D469622B53DFD4D3B54BC8ED7C90A47DADA4B32BC1EA7432992A89C340C` |
| Unpacked application | `dist/FlowPilot/`, 1,111,645,305 bytes across 1,203 files |
| Executable | `dist/FlowPilot/FlowPilot.exe`, 24,885,089 bytes |
| Executable SHA-256 | `D17FEC1C94918520CAF51B3F250897875671B6BB0B401429315AA08999ABF52E` |
| Bundled assets | Faster-Whisper base and small models; Silero VAD ONNX assets |
| Signing | `NotSigned` developer candidate |
| Local strict gate | 54 passed, 0 skipped, 0 failed in 175.07 s with `--require-all` and this executable |
| Hosted CI gate | [Run 40005496898](https://github.com/abishekvr0910/flowpilot/actions/runs/40005496898) passed on Windows for commit `2d3d5c4`: 47 passed, 7 headless skips, 0 failed; Node integration and binary smoke passed |
| Standalone smoke | Passed on the promoted `dist/FlowPilot/` executable, including named mutex, duplicate launch, bundled assets and clean exit |
| Offline self test | Passed on promoted executable with empty isolated Hugging Face cache and offline flags; zero cache files created |

The archive passed a full CRC read of its 1,203 members. Its embedded
`FlowPilot.exe` has the same SHA-256 as the unpacked executable and the one
used for live testing. A filename scan found no `wispr_renderer`,
`wispr_bridge`, `flow.sqlite`, `access_token`, `.env`, or `private` member.
That is a filename scan, not a byte level rights audit or packet capture.
The [live validation note](../testing/MEDIA_AUDIO_PRESENCE_VALIDATION_2026-10-23.md)
records the media, F11, PowerPoint, hidden F9, and mixed DPI evidence,
including failed attempts that were not counted.

The hosted runner cannot perform physical keyboard and window checks; those
seven skips are not passes. The local `--require-all` run supplies that
separate evidence. A public general release remains held for real user
pilot feedback, including paste reliability and real speaker language
accuracy.

The later [remediation verification report](../reviews/2026-10-23-remediation-verification.md) records a separate unsigned development executable built from uncommitted repairs. It does not replace this RC2 archive or its source identity, hashes, hosted CI result, or public release status.

## Local candidate: v3.1.0-RC2, Windows x64

RC2 was rebuilt directly from committed local `master` at [`f398ba6`](https://github.com/abishekvr0910/flowpilot/tree/f398ba6) (tagged `v3.1.0-RC2`). All in-flight fixes for atomic config serialization, count-verified injection, spoken tab commands, meeting decision parsing, hosted CI model provisioning, and offline tokenizer lookup are formally committed and validated.

| Item | Measured value |
|---|---|
| Archive | `dist/FlowPilot-v3.1.0-RC2-win64.zip` |
| Archive size | 772,922,171 bytes |
| Archive SHA-256 | `7BC756F4910D13D2E921FC1B20A784FB25539D02664F474C8BBBCBCB08C66D89` |
| Unpacked application | `dist/FlowPilot/` (1,111,617,128 bytes across 1,203 files) |
| Executable | `dist/FlowPilot/FlowPilot.exe` (24,856,912 bytes) |
| Executable SHA-256 | `42651DB5FE386A323D3C05CA52D1B3D7AB461A0592AA927BA906B7E11F52103F` |
| Signing | `NotSigned` by Windows Authenticode inspection |
| Bundled models | Faster-Whisper `base` and `small`, plus Silero VAD v5 ONNX assets |
| Source gate | **49 passed, 4 skipped, 0 failed** in 106.94 seconds using `python -X utf8 tests/run_all_tests.py` on local desktop (skips are headless injection fixtures) |
| Hosted CI gate | **46 passed, 7 skipped, 0 failed**, plus full-stack Node.js integration and standalone binary smoke test passed on GitHub Actions ([Run 39809935723](https://github.com/abishekvr0910/flowpilot/actions/runs/39809935723), 5m 52s) |
| Standalone gate | Smoke passed on final `dist/FlowPilot/`: named mutex, duplicate exit, bundled assets, clean termination |
| Offline self-test | Staged executable loaded its bundled base model and transcribed a SAPI fixture in 12.52 seconds with offline flags and an isolated empty cache; exit code 0, cache remained empty |

Archive CRC verification (`python -m zipfile -t`) passed. Its 1,203 members contain one `FlowPilot/FlowPilot.exe` whose SHA-256 matches the unpacked executable. Filename inspection found no `wispr_renderer`, `wispr_bridge`, `flow.sqlite`, or `__pycache__` entry. This is a filename scan, not proof that every dependency or byte has been rights-cleared. The source suite includes a socket-level egress test; no whole-system packet capture was run against this exact binary.

The 461 MiB `small` model and 138.5 MiB `base` model account for most of the unpacked size. Both remain bundled for offline multilingual use. RC2 is unsigned, so Windows SmartScreen may warn. Code signing and broader customer-machine compatibility testing remain before general release.

Public distribution remains held pending human pilot testing (measuring paste reliability and real-speaker English, Hindi, Tamil, and Malayalam transcription).

### Independent integrity check

```powershell
Get-FileHash -Algorithm SHA256 .\dist\FlowPilot-v3.1.0-RC2-win64.zip
# 7BC756F4910D13D2E921FC1B20A784FB25539D02664F474C8BBBCBCB08C66D89
Get-FileHash -Algorithm SHA256 .\dist\FlowPilot\FlowPilot.exe
# 42651DB5FE386A323D3C05CA52D1B3D7AB461A0592AA927BA906B7E11F52103F
python -m zipfile -t .\dist\FlowPilot-v3.1.0-RC2-win64.zip
```

## Historical published release: v3.0.2

The previous published release is [`v3.0.2-release`](https://github.com/abishekvr0910/flowpilot/releases/tag/v3.0.2-release), source commit `b9bd76396b2883fa2e87e8b131d231dc39c34515`. Its published asset was `FlowPilot-v3.0.2-win64.zip` (252,311,634 bytes; SHA-256 `985e031c7af2617e4c03138d1a00472607ff9f9e1d2cff636827f26077f63f74`). These historical values do not validate RC2.
