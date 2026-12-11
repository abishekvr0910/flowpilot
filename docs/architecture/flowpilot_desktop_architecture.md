# FlowPilot Desktop Architecture & Cross-Platform Blueprint

> **Architecture overview:** Diagrams describe component intent and may omit newer pilot features. Windows is the published distribution target; Linux and macOS adapters are development paths. For current storage behavior and verification status, see [PRIVACY.md](../../PRIVACY.md) and [live CI](https://github.com/abishekvr0910/flowpilot/actions/workflows/ci.yml).

## 1. System Architecture Overview

FlowPilot is designed as an event-driven, local-first voice intelligence desktop system. It provides instant, cross-application speech-to-text dictation with automatic background audio ducking, context-aware formatting, and active-window text injection.

```mermaid
flowchart TD
    subgraph User Interaction
        Hotkey[Global Hotkey: Ctrl+Shift+Space / F9] --> MsgLoop[Win32 Message Loop]
        HUDClick[Floating Pill Mic Click] --> StateBridge[State Bridge]
        TrayClick[System Tray Action] --> StateBridge
    end

    subgraph Desktop Shell [PySide6 Native Desktop Shell]
        HUD[Floating HUD Pill: WS_EX_NOACTIVATE]
        Tray[System Tray Manager: QSystemTrayIcon]
        Settings[Settings & History Dialog]
        StateBridge --> HUD
        StateBridge --> Tray
    end

    subgraph Core Engine [FlowOrchestrator]
        SessionCtrl[Authoritative Session Controller]
        MsgLoop --> SessionCtrl
        HUDClick --> SessionCtrl
        TrayClick --> SessionCtrl
        
        SessionCtrl --> Ducker[Audio Ducker: pycaw CoreAudio]
        SessionCtrl --> Recorder[Audio Recorder: 16kHz Mono]
        SessionCtrl --> Inspector[Window Inspector: Win32 API]
        SessionCtrl --> STT[STT Engine: Faster-Whisper, or Parakeet EN via transcribe.cpp]
        SessionCtrl --> ContextProc[Context Processor: Format & Tone]
        SessionCtrl --> Injector[Text Injector: Atomic Clipboard Paste]
    end

    SessionCtrl -- State Updates --> StateBridge
```

---

## 2. Platform-Independent Abstraction Layer

To ensure future portability to macOS and Linux while maintaining native OS responsiveness, FlowPilot decouples OS-specific operations behind clean interfaces:

```
+-------------------------------------------------------------------+
|                        FlowOrchestrator                          |
+-------------------------------------------------------------------+
        |                    |                     |
        v                    v                     v
[HotkeyInterface]   [AudioCaptureInterface]  [TextInjectionInterface]
  - Win32RegisterHK    - SoundDevice/PortAudio   - Win32AttachThreadInput
  - macOS CGEventTap                             - macOS Accessibility AX
        |                    |                     |
        v                    v                     v
[AudioDuckerInterface] [WindowInspectorInterface] [FloatingHUD]
  - Win32 pycaw          - Win32 GetForegroundWindow - PySide6 Frameless
  - macOS CoreAudio      - macOS NSWorkspace          - Win: WS_EX_NOACTIVATE
                                                      - Mac: NSWindow.Level
```

### 2.1 Hotkey Service (`HotkeyInterface`)
* **Windows Implementation:**
  - `engine/hotkey_service.py` using `RegisterHotKey(hWnd, id, fsModifiers | MOD_NOREPEAT, vk)`.
  - Posts `WM_HOTKEY` to a dedicated message thread queue.
  - Kernel-level intercept eliminates hook timeouts (`LowLevelHooksTimeout`) and elevated process drops.
* **macOS Implementation Requirements:**
  - Requires **Quartz Event Taps** (`CGEventTapCreate`) or `NSEvent.addGlobalMonitorForEventsMatchingMask`.
  - Requires `NSAppleEventsUsageDescription` and macOS Accessibility Permissions (`AXIsProcessTrustedWithOptions`).
  - Alternatively, Carbon global hotkeys (`RegisterEventHotKey`).

### 2.2 Text Injection (`TextInjectionInterface`)
* **Windows Implementation:**
  - `engine/text_injector.py`
  - Captures foreground window HWND before recording.
  - Restores target focus via `win32process.AttachThreadInput` and `AllowSetForegroundWindow(-1)`.
  - Preserves user clipboard: snapshots restorable formats (`engine/clipboard_snapshot.py`) -> copies text -> sends synthetic `Ctrl + V` via `win32api.keybd_event` -> after 1.8 s (3.5 s for slow apps, 5 s for remote sessions) restores the snapshot only if the clipboard still holds FlowPilot's text. If the clipboard holds content that can't be restored exactly, it is left alone and the text is typed or held for Copy Last.
* **macOS Implementation Requirements:**
  - Direct Accessibility API: `AXUIElementCopyAttributeValue` with `kAXFocusedUIElementAttribute`, then `AXUIElementSetAttributeValue(focusedElem, kAXSelectedTextAttribute, text)`.
  - Fallback: AppleScript / `NSPasteboard` + simulated `Cmd + V` (`CGEventCreateKeyboardEvent`).

### 2.3 Floating HUD ("Flow Pill") Non-Activation (`FloatingHUDInterface`)
* **The Non-Activation Rule:**
  - If clicking the microphone button activates the HUD window, the user's active editor (e.g., Notepad, VS Code) loses focus.
  - Subsequent text paste would target the HUD itself instead of the document.
* **Windows Solution:**
  - Set Win32 extended style `WS_EX_NOACTIVATE (0x08000000)` and `WS_EX_TOPMOST (0x00000008)` via `SetWindowLongW`.
  - PySide6 window flags: `Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus`.
* **macOS Solution:**
  - Set `NSWindow.level = .floating` or `.statusBar`.
  - Override `canBecomeKeyWindow` and `canBecomeMainWindow` to return `false`.
  - Set `collectionBehavior = [.canJoinAllSpaces, .stationary]`.

### 2.4 Audio Ducking (`AudioDuckerInterface`)
* **Windows Solution:**
  - `engine/audio_ducker.py` using `pycaw` and `comtypes.CoInitialize()`.
  - Iterates over all active audio sessions in `AudioUtilities.GetAllSessions()`.
  - Excludes own process PID; mutes or attenuates third-party media players (Spotify, Chrome, VLC).
  - Restores volume in `finally` blocks to guarantee audio is never left muted.
* **macOS Solution:**
  - Uses `AudioHardwareService` or `CoreAudio` HAL API to observe and adjust default output session or target application audio units.

---

## 3. Authoritative Session Lifecycle

```mermaid
sequenceDiagram
    participant User
    participant HotkeyService
    participant Orchestrator
    participant AudioDucker
    participant AudioRecorder
    participant STTEngine
    participant TextInjector
    participant FloatingHUD

    User->>HotkeyService: Press Ctrl+Shift+Space / F9
    HotkeyService->>Orchestrator: toggle_dictation()
    Orchestrator->>AudioDucker: start_ducking() (Mute background)
    Orchestrator->>AudioRecorder: start_recording() (16kHz PCM)
    Orchestrator->>FloatingHUD: State: "listening" (Red Pulse + Waveform)
    
    User->>HotkeyService: Press Ctrl+Shift+Space / F9 (or speak finishes)
    HotkeyService->>Orchestrator: toggle_dictation()
    Orchestrator->>AudioDucker: stop_ducking() (Restore volume)
    Orchestrator->>FloatingHUD: State: "processing" (Amber Spinner)
    Orchestrator->>AudioRecorder: stop_recording() -> WAV bytes
    Orchestrator->>STTEngine: transcribe(WAV) -> "raw_text"
    Orchestrator->>TextInjector: inject(formatted_text, target_hwnd)
    TextInjector->>User: Pasted into Notepad / Active App
    Orchestrator->>FloatingHUD: State: "pasted" (Green Check)
    Note over FloatingHUD: Wait 1.2s -> Return to Idle
    Orchestrator->>FloatingHUD: State: "idle"
```

---

## 4. Model Storage & Offline Inference Strategy

1. **Local Inference:**
   - Whisper models run on `faster-whisper` (CTranslate2): `base` is bundled, `small`/`medium` and accuracy mode (`large-v3-turbo`, NVIDIA GPU only) are optional.
   - `STTEngine.resolve_model_path` looks in `FLOWPILOT_MODEL_DIR`, then the bundled `models/` folder (`_internal/models` in a packaged build), then the project's `models/` folder. It does not read the Hugging Face cache. Downloaded models go to `%USERPROFILE%\.flowpilot\models`.
   - Whisper `base` weight files: `model.bin` (~145MB), `config.json`, `tokenizer.json`, `vocabulary.txt`.
   - English can instead run on `parakeet-en` (`engine/parakeet_engine.py`): one GGUF file (`parakeet-unified-en-0.6b-Q8_0.gguf`, 731 MB) in `.flowpilot\models\parakeet-unified-en-0.6b`, run by transcribe.cpp on Vulkan or the CPU. While recording, a feeder sends new 16 kHz audio to a transcribe.cpp stream every 0.25 s (`StreamFeeder`, `AudioRecorder.get_pcm16k_since`), so at stop only the last moment is decoded. Any Parakeet failure falls back to Whisper.
2. **First-Run Behavior:**
   - The current runtime loads with `local_files_only=True`. If weights are missing, model loading fails with provisioning guidance; it does not download them during dictation.
   - Provision the selected model explicitly on a connected setup machine as described in [QUICKSTART.md](../../QUICKSTART.md#running-current-source), or transfer a complete verified model directory/cache through an approved offline process. An empty cache directory is insufficient.
