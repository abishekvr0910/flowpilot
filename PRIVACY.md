# FlowPilot Privacy Policy & Architecture Disclosure

**Last reviewed:** November 14, 2026<br/>
**Scope:** Version 3.2.3 source and follow-up runtime hardening. The latest published download checked on this date is v3.1.3; source changes do not update existing binaries.

---

## 🔒 Executive Summary

FlowPilot is designed for local speech processing. This page describes what the current source code does; it is not a third-party privacy certification.

1. **100% Offline Local Inference:** Speech recognition uses local models. Current source automatically selects CUDA where available, with CPU INT8 fallback; the optional Tamil specialist uses ONNX Runtime.
2. **Local Dictation Path:** The core dictation path does not upload microphone audio to a remote speech service. Setup downloads, optional integrations, and the application receiving the text have separate network behavior.
3. **Local Window Metadata:** FlowPilot reads the foreground window handle, title, and process name through Win32 APIs; it does not capture screenshots for dictation context. Current diagnostics can print the active window title.
4. **Dictation Never-Store by Default:** With `save_history_text: false`, completed dictation transcripts and WAV audio are not added to the History Vault. Existing saved entries and meeting notes are separate and are not erased by changing this setting.
5. **No Remote Telemetry by Default:** Optional pilot diagnostic metrics are disabled by default (`telemetry_enabled: false`) and are not written for dictations in never-store mode.

---

## 1. What Data FlowPilot Processes

| Data Type | Processed Locally? | Sent Over Network? | Stored on Disk? |
|:---|:---:|:---:|:---:|
| **Microphone Audio** | Yes | No upload in the local dictation path | Only when dictation history is enabled: completed WAV files in the local vault |
| **Transcribed Text** | Yes | No upload in the local dictation path | Only when dictation history is enabled; meeting notes are stored separately when used |
| **Active Window Metadata** | Yes (handle, title, process name) | No upload in the local dictation path | The opt-in vault records the target app; console capture can also retain window titles independently of history |
| **Configuration Settings** | Yes | The optional loopback API exposes settings to connected clients | Yes (`%USERPROFILE%\.flowpilot\config.json`) |
| **Pilot Diagnostic Metrics** | Optional | No remote telemetry in the current implementation | Only if both `telemetry_enabled` and dictation history are enabled |

---

## 2. Local Data Lifecycle

- **Recording Buffer:** Audio frames are captured in RAM for transcription. With dictation history enabled, completed audio is saved as a WAV file in the vault. Python memory management does not guarantee forensic erasure of old buffers.
- **Warm Microphone:** Desktop startup opens a microphone stream to maintain the short pre-roll buffer before a dictation trigger; idle standby streams release automatically after `idle_mic_backoff_sec` (60 seconds by default), and quitting releases the stream immediately. Releasing an idle stream clears its pre-roll buffer, so the next dictation cold-opens the stream without pre-roll: start speaking when the HUD shows Recording (and the start chime plays, if chimes are on). FlowPilot shows Recording only after the microphone delivers audio. The opt-in **Keep microphone ready** switch in Settings (beside the dictation shortcut) sets `idle_mic_backoff_sec` to `0`, keeping the selected microphone open while FlowPilot runs so words spoken as you press the shortcut are captured. While it is on, Windows shows the microphone as in use and some Bluetooth headsets switch to call-quality audio. In both modes the pre-roll is a short in-memory buffer that never leaves the device, and quitting releases the microphone. History-off does not mean the active/warm stream is closed until backoff or quit.
- **Dictation History:** `save_history_text: false` (default) prevents new dictation audio, transcript text, legacy config history, insights, and pilot metrics from being written. It does not erase existing records. When explicitly enabled, `~/.flowpilot/history/history_vault.json` stores raw and formatted transcripts, date, language, duration, and target application; `~/.flowpilot/history/audio/` stores associated WAV files. `FLOWPILOT_CONFIG_DIR` can relocate this data. The History view can delete individual entries or clear unstarred entries. Starred entries remain until separately deleted.
- **Meeting Notes:** Meeting transcription and notes are stored locally under `~/.flowpilot/meetings/` when the meeting feature is used.
- **Scratchpad:** Text entered into the scratchpad is autosaved separately to `~/.flowpilot/scratchpad_autosave.txt`. Dictation-history settings do not disable this feature's storage.
- **Clipboard Recovery Buffer:** The most recent dictation text is also cached in process memory for "Copy Last Dictation". This is separate from the persistent history vault.
- **Console Output:** Dictation progress messages use counts and timings, but diagnostics can also include window titles, process names, local paths, and exception details. Capturing stdout can persist that metadata even with history disabled. Inspect logs before sharing; complete diagnostic redaction has not been established.

New profiles default to history off; existing profiles retain their saved setting. Disabling history prevents new writes through the completed-dictation persistence path, but does not erase old entries, exports, backups, or data saved by other features. The in-memory recovery buffer is replaced by later dictations and cleared when the process exits.

Local JSON/text/WAV files are not encrypted by FlowPilot. Protection depends on your Windows account, filesystem permissions, and disk encryption. Never-store mode is not a guarantee against Windows paging/crash dumps, third-party clipboard history or synchronization, destination-app storage, or filesystem backups. Before an automatic paste, FlowPilot keeps an in-memory copy of every clipboard format it can put back exactly (text, HTML, RTF, images, file lists) and restores it shortly after the paste, only if the clipboard still holds the dictation. If the clipboard holds content it cannot restore exactly, such as an embedded Office object, FlowPilot leaves the clipboard untouched: it types a single-line dictation instead and keeps a multi-line dictation for Copy Last Dictation.

---

## 3. Network Egress Audit

The core dictation engine operates strictly zero-egress. The [network egress regression test](tests/test_network_egress.py) blocks attempted non-loopback socket calls in its tested paths during:
- Model loading
- Hotkey registration
- Microphone capture
- Transcription
- Text formatting
- Text injection

This test is useful evidence for those paths, not a guarantee about every runtime configuration or a replacement for an independent network audit. The optional local integration API binds to loopback. Any separately configured local LLM integration should be evaluated under the user's own network policy.

Optional local text transforms send selected text or the latest dictation to the configured loopback model service. That service is a separate process with its own logging, retention, and network configuration. The optional integration API requires a separate user-provided token for REST/WebSocket access; keep it on loopback and do not expose it through LAN bindings, port forwarding, or public tunnels. API uploads are a separate path from desktop microphone dictation, and the desktop never-store setting does not establish zero temporary-file usage in the HTTP framework.

User-installed Python hooks in `~/.flowpilot/transforms.py` execute inside the application with the user's permissions and receive text and context. They are not sandboxed and have no enforced execution deadline or network restriction. Install only code you trust; the core offline-path guarantees do not constrain custom hooks.

### 3.1 Software Update Checks

FlowPilot includes an optional, non-intrusive software update checker (`engine/update_checker.py`):
- **Endpoint:** `https://api.github.com/repos/abishekvr0910/flowpilot/releases?per_page=20`
- **Purpose:** Discovers new official FlowPilot releases and release notes.
- **Cadence:** Evaluates once at application launch (after a 5-second warmup) and every 24 hours while running.
- **Payload:** An HTTPS GET request with the application version in its `User-Agent` (`FlowPilot-Desktop/<version> (Windows NT 10.0; x64)`). The update request does not include audio, transcripts, or window metadata. GitHub and network intermediaries can observe ordinary connection metadata, including the source IP address; FlowPilot cannot guarantee their retention practices.
- **User Control:** Automatic update checking can be toggled on or off at any time in **Settings > Check for updates automatically**.

---

## 4. Cloud Mode

Cloud transcription is disabled in the current source. Setting `engine_mode` to `"cloud"` raises an error; it is not a supported fallback. The local OpenAI-compatible API is an integration endpoint on `127.0.0.1`, not an OpenAI cloud connection.

The optional web companion no longer offers cloud transcription or asks for
Groq/OpenAI keys. On the next configuration load, old unused cloud provider and
API key fields are removed from the loaded settings, and the active config file
is rewritten when its storage is writable. Existing backups and copies are not
erased by this migration.

---

## 5. Contact & Auditing

FlowPilot is open-source under the MIT license, with separately licensed dependencies and assets. Use [SUPPORT.md](SUPPORT.md) for ordinary problems and [SECURITY.md](SECURITY.md) for private vulnerability reporting. See [TRUST.md](TRUST.md) for evidence and release scope.
