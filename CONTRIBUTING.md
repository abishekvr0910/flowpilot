# Contributing to FlowPilot

Thank you for your interest in improving FlowPilot! We welcome contributions from developers, designers, accessibility advocates, and voice interface enthusiasts.

FlowPilot is an offline-first, local voice workstation for Windows designed for developers and privacy-conscious professionals. Our core architectural commitment is **zero cloud data egress during dictation**: speech capture, recognition, and writing intelligence execute entirely on-device.

---

## 🛠️ Development Setup

### Prerequisites
- **Operating System:** Windows 10 or Windows 11 (64-bit)
- **Runtime:** Python 3.10, 3.11, or 3.12 (64-bit)
- **Version Control:** Git
- **Hardware:** Functional microphone (USB headset or built-in array)

### Setting Up the Environment

```powershell
# 1. Clone the repository
git clone https://github.com/abishekvr0910/flowpilot.git
cd flowpilot

# 2. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install dependencies
pip install -r requirements.txt
```

### Command reference

<!-- AUTO-GENERATED: from package.json "scripts" and pyproject.toml [project.scripts]; regenerate with /update-docs -->
| Command | Description |
|---------|-------------|
| `npm test` | Node client test of the REST and WebSocket API (`tests/test_fullstack_node_client.mjs`) |
| `npm run test:api` | API and WebSocket suite (`tests/test_api_and_websocket.py`) |
| `npm run test:py` | Full Python audit runner (`tests/run_all_tests.py`) |
| `npm run start:web` | Optional web companion on `127.0.0.1:8765` (needs `FLOWPILOT_API_TOKEN`) |
| `npm run start:desktop` | Desktop app (`desktop_app.py`) |
| `flowpilot` | Console entry point installed by `pip install .` (`desktop_app:main`) |
<!-- END AUTO-GENERATED -->

### Environment variables

FlowPilot needs no environment variables for normal use. These are read by the code for isolation, testing and release work.

<!-- AUTO-GENERATED: from os.environ reads in engine/, desktop_app.py, scripts/ and tests/; regenerate with /update-docs -->
| Variable | Read by | Purpose |
|----------|---------|---------|
| `FLOWPILOT_CONFIG_FILE` | `engine/config.py` | Exact `config.json` path. Takes precedence over `FLOWPILOT_CONFIG_DIR` |
| `FLOWPILOT_CONFIG_DIR` | `engine/config.py`, `engine/user_transforms.py`, `engine/writing_intelligence.py` | Profile folder (default `~/.flowpilot`). Stage it before importing engine modules |
| `FLOWPILOT_MODEL_DIR` | `engine/model_downloader.py`, `engine/prompt_budget.py`, `engine/onnx_asr/harness.py` | Model folder; checked before `models/` and `~/.flowpilot/models` |
| `FLOWPILOT_MUTEX_NAME` | `engine/single_instance.py` | Single-instance mutex name (default `Global\FlowPilot_Desktop_SingleInstance_Mutex`) |
| `FLOWPILOT_PIPE_NAME` | `desktop_app.py` | Single-instance IPC pipe name (default `FlowPilot_Desktop_SingleInstance_Pipe`) |
| `FLOWPILOT_HEADLESS` | `desktop_app.py`, `engine/update_checker.py`, `tests/notepad_harness.py` | Any value skips the setup wizard and dashboard and keeps the update check off; `1` makes desktop suites treat the session as non-interactive |
| `FLOWPILOT_NO_NETWORK` | `engine/update_checker.py` | Any value keeps the update check off |
| `FLOWPILOT_API_TOKEN` | `engine/server.py` | Required by the optional API: a random value of at least 32 characters |
| `FLOWPILOT_TEST_EXE` | `tests/test_standalone_binary_smoke.py`, `tests/test_release_integrity_fixes.py` | Packaged `FlowPilot.exe` to test instead of `dist/FlowPilot/FlowPilot.exe` |
| `FLOWPILOT_SMOKE_USE_CALLER_PROFILE` | `tests/test_standalone_binary_smoke.py` | `1` lets the smoke test use the caller's profile instead of an isolated one |
| `FLOWPILOT_FFMPEG` | `scripts/acquire_real_voice_corpus.py` | ffmpeg path when it is not on `PATH` |
| `FLOWPILOT_SIGN_PFX_PATH`, `FLOWPILOT_SIGN_PASSWORD`, `FLOWPILOT_SIGN_CERT_BASE64`, `FLOWPILOT_SIGN_THUMBPRINT`, `FLOWPILOT_SIGN_SUBJECT` | `scripts/package_windows_release.py`, `scripts/sign_authenticode.py`, `scripts/package_installer.py` | Authenticode signing inputs, used when the matching command-line option is absent. Secrets: never commit, log or paste them |
<!-- END AUTO-GENERATED -->

---

## 🧪 Running Test Suites

FlowPilot enforces strict regression, specification, and safety testing. All code changes must pass the full audit suite before merging.

### 1. Master Automated Audit Suite (78 Suites)
Runs all standalone regression suites registered in `tests/run_all_tests.py` (78 on 2026-11-23; the runner prints the current count) sequentially as isolated subprocesses, covering VAD, CTranslate2 speech recognition, FactGuard preservation, Win32 hotkeys, network egress, and text injection:
```powershell
python -X utf8 tests/run_all_tests.py
```
> [!NOTE]
> Release promotion requires passing all suites without interactive skips:
> `python -X utf8 tests/run_all_tests.py --require-all`

### 2. Single Suite Execution
You can run any individual test suite directly with Python or pytest:
```powershell
python -X utf8 tests/test_writing_intelligence.py
# or via pytest:
python -X utf8 -m pytest tests/test_writing_intelligence.py -q
```

### 3. Offline Acoustic Self-Test
Synthesizes speech on Windows via SAPI and verifies local Faster-Whisper CPU decoding without internet access:
```powershell
python desktop_app.py --self-test
```

### 4. Zero Cloud Egress Verification
Ensures that all non-loopback network calls are strictly blocked and that audio/transcripts never leave the host:
```powershell
python -X utf8 tests/test_network_egress.py
```

### 5. Packaged Standalone Binary Smoke Test
Verifies PyInstaller packaging, single-instance mutex handling, and bundled asset integrity:
```powershell
python -X utf8 tests/test_standalone_binary_smoke.py
```

---

## 📐 Architecture & Coding Guidelines

Every contribution must honor FlowPilot's architectural invariants:

### 1. Zero Cloud Egress Invariant
- **Rule:** Audio capture, tensor conversion, transcription, and text formatting must execute 100% on-device (`127.0.0.1` loopback only).
- **Rule:** Never introduce third-party analytics, remote crash telemetry, or cloud AI endpoints into the dictation pipeline.
- **Rule:** Model provisioning must be an explicit, user-initiated HTTPS setup action (via `engine/model_downloader.py`) and must never be triggered implicitly from the dictation loop.

### 2. Truthful Status Invariant
- **Rule:** Never report an injection as `CONFIRMED` unless physically verified in the target application buffer via Win32 `WM_GETTEXT` or UI Automation `IUIAutomationValuePattern`.
- **Rule:** The `InjectionStatus` enum drives all UI feedback. If a target is unreadable or elevated, report `UNVERIFIED_DISPATCH` or `SAFE_REFUSAL` honestly.

### 3. Target Window & Clipboard Safety
- **Rule:** Floating HUD windows must strictly maintain `WS_EX_NOACTIVATE (0x08000000)` and `Qt.WindowDoesNotAcceptFocus` so they never steal keyboard focus from the user's active window.
- **Rule:** When injecting into terminals (`cmd.exe`, `powershell.exe`, `WindowsTerminal.exe`), use dual-mode injection (`KEYEVENTF_UNICODE` typing or `Shift+Insert` paste) to avoid shell clipboard collisions.
- **Rule:** Never lose or overwrite the user's clipboard. `engine/clipboard_snapshot.py` captures every format it can restore byte for byte before a paste, and restores only if the clipboard still holds FlowPilot's text (same sequence number and same text, checked and written under one clipboard ownership). A newer copy is left alone. When the clipboard holds content that cannot be restored exactly (embedded objects, private handles), do not touch it: type a single line, or hold multi-line text for Copy Last Dictation.
- **Rule:** Restore only after the app has had time to read the paste: 1.8 s normally, 3.5 s for slow apps and 5 s for remote sessions (`SLOW_APP_PROCESSES` and `REMOTE_APP_PROCESSES` in `engine/text_injector.py`).

### 4. Deterministic FactGuard Preservation
- **Rule:** Any changes to `ContextProcessor` or `WritingIntelligence` must strictly preserve numbers, currency, dates, technical tokens, and negations (`not`, `never`) without hallucination or truncation.

### 5. Subprocess & Encoding Invariant
- **Rule:** Every `subprocess` call must pass `encoding="utf-8", errors="replace"` and child processes must run with `-X utf8`.
- **Rule:** Use `logging.getLogger("FlowPilot.<Module>")` in new or touched modules.

---

## 📦 Building the Standalone Package

To package FlowPilot into a standalone Windows distribution:

```powershell
# 1. Compile with PyInstaller
python -m PyInstaller flowpilot.spec --noconfirm

# 2. Copy the licence notices of the packages that were bundled into licenses/python/
python -X utf8 scripts/collect_license_notices.py

# 3. Package into release ZIP with SHA-256 manifest and optional Authenticode signing
python scripts/package_windows_release.py --bundle dist/FlowPilot --archive dist/FlowPilot-v3.2.5-windows-x64.zip
```
PyInstaller writes the bundle to `dist/FlowPilot/`, and the packaging script writes the ZIP named by `--archive`. Signing is optional: pass `--cert`, `--thumbprint` or `--subject` (or the `FLOWPILOT_SIGN_*` variables above). Run `python scripts/package_windows_release.py --help` for every option.

---

## 🤝 Submitting Changes

1. **Create an Issue:** Before submitting large architectural changes, open an issue to discuss your proposal against existing [specs](docs/specs/).
2. **Branch Naming:** Use descriptive branch prefixes:
   - `feature/your-feature-name`
   - `fix/issue-description`
   - `docs/documentation-update`
3. **Run the Audit Suite:** Verify that `python -X utf8 tests/run_all_tests.py` passes cleanly with zero failures.
4. **Commit Messages:** Follow the [Conventional Commits](https://www.conventionalcommits.org/) format (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).
5. **Open a Pull Request:** Submit your PR against `master`. Hosted CI will verify tests, code compilation, and package smoke before review.
