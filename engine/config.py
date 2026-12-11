"""Feature 28: Atomic configuration and persistent input migration."""
import json

import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import List, Dict, Any
import sys

def _secure_file_permissions(path: Path, is_dir: bool = False):
    """Enforces owner-only permissions (0o700 for directories, 0o600 for config files) on POSIX."""
    if sys.platform != "win32":
        try:
            mode = 0o700 if is_dir else 0o600
            os.chmod(path, mode)
        except OSError:
            pass

logger = logging.getLogger("FlowPilot.Config")

def get_config_file() -> Path:
    env_file = os.environ.get("FLOWPILOT_CONFIG_FILE")
    if env_file:
        return Path(env_file)
    env_dir = os.environ.get("FLOWPILOT_CONFIG_DIR")
    if env_dir:
        return Path(env_dir) / "config.json"
    return Path.home() / ".flowpilot" / "config.json"

def get_config_dir() -> Path:
    return get_config_file().parent

CONFIG_FILE = get_config_file()
_CONFIG_WRITE_LOCK = threading.RLock()

DEFAULT_CONFIG: Dict[str, Any] = {
    "engine_mode": "local",  # Local Faster-Whisper; cloud mode is rejected by STTEngine
    "local_model_size": "base",  # "tiny", "base", "small", "medium"
    "device": "auto",  # "auto", "cpu", "cuda" (auto-detects CUDA GPU with graceful CPU fallback)
    "compute_type": "auto",  # "auto", "int8", "float16", "float32"
    "beam_size": 1,  # Default greedy decoding (3x faster than beam search on CPU)
    "vad_filter": False,  # Pre-gated dictation audio does not require redundant VAD chunking (~480ms saved)
    "language": "en",  # Default English avoids ~1,060ms language-detection pass; 'auto' available in settings
    "translate_to_english": False,  # Real-time Whisper translation of foreign speech to English
    "enable_code_switching": True,
    "tamil_script_mode": "tamil",  # "tamil" (native தமிழ் script) or "tanglish" (Latin phonetic transliteration)
    "hotkey": "<ctrl>+<shift>+<space>",  # or push-to-talk key
    "hotkey_exclusive": False,  # Preserve legacy aliases until a shortcut is explicitly chosen
    "hold_to_mute_enabled": False,
    "mute_hotkey": "Ctrl+Space",
    "hotkey_mode": "toggle",  # "toggle" (press to start, press to stop) or "push_to_talk"
    "active_tone_mode": "developer",  # one of ProfileResolver.VALID_PROFILES, e.g. "developer", "professional", "casual", "email", "verbatim"
    "auto_detect_active_app": True,
    "custom_vocabulary": [
        "Kubernetes", "GraphQL", "FastAPI", "Pydantic", "PostgreSQL",
        "Next.js", "TypeScript", "Python", "Whisper", "Docker", "AWS Lambda"
    ],
    "telemetry_enabled": False,  # Default disabled; opt-in required for pilot diagnostics
    "save_history_text": False,  # Never-store by default: no dictation vault, insights, or pilot metrics writes
    "auto_stop_on_silence": False,  # Manual toggle control by default; opt-in auto-stop prevents premature cutoffs
    "silence_timeout_sec": 2.5,  # Generous conversational pause (prevents cutting off natural speech)
    "hud_style": "mascot",  # "mascot" (Cartoon companion Pilot) or "wave" (Wispr dynamic bars)
    "overlay_theme": "none",  # Theme pack id for the word overlay; "none" keeps it off (opt-in)
    "meeting_retention_days": 0,  # 0 = keep indefinitely, or 7, 30, 90, 365 days
    "enable_local_llm": False,  # Optional local writing model for open-ended voice edits/rewrites
    "local_llm_endpoint": "http://127.0.0.1:11434",  # Strictly localhost only
    "local_llm_model": "",  # Explicit model identity required; no silent guessing
    "local_llm_timeout": 3.0,  # Strict wall-clock deadline in seconds
    "local_text_repair_enabled": False,  # Feature 30: Opt-in local SLM text repair sandbox (Spec 0004)
    "user_transforms_enabled": False,  # Option A: disabled by default on new & upgraded profiles until explicit opt-in
    "user_transform_timeout_sec": 3.0,  # Hard deadline covering cold worker boot, script loading & execution
    "audio_input_selection": {"mode": "default"},  # Feature 28: Persistent endpoint identity or system default
    "sound_effects_enabled": True,  # Subtle earcon chimes on dictation start/stop
    "post_roll_ms": 150,  # Push-to-talk acoustic tail buffer (0 to 300ms)
    "idle_mic_backoff_sec": 60.0,  # Release standby pre-roll mic stream after idle timeout
    "smart_pause_during_calls": True,  # Auto-pause dictation when Zoom/Teams/Discord holds mic
    "check_for_updates": True,  # Non-intrusive update check outside of dictation
    "last_update_check_ts": 0,  # Timestamp of last update query
    "history": []
}

OBSOLETE_CLOUD_KEYS = frozenset({"cloud_provider", "groq_api_key", "openai_api_key"})


def local_only_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Drop unsupported cloud credentials and normalize legacy cloud mode."""
    clean = {key: value for key, value in config.items() if key not in OBSOLETE_CLOUD_KEYS}
    if "engine_mode" in clean:
        clean["engine_mode"] = "local"
    return clean

def load_config() -> Dict[str, Any]:
    cfg_file = get_config_file()
    if not cfg_file.exists():
        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        _secure_file_permissions(cfg_file.parent, is_dir=True)
        save_config(DEFAULT_CONFIG)
        return DEFAULT_CONFIG.copy()
    try:
        with open(cfg_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Close the Windows read handle before an atomic replacement.
        from engine.audio_devices import migrate_legacy_audio_config
        changed = migrate_legacy_audio_config(data)
        clean_data = local_only_config(data)
        changed = changed or clean_data != data
        config = {**DEFAULT_CONFIG, **clean_data}
        hk = config.get("hotkey", "<ctrl>+<shift>+<space>")
        if "+space" in hk and "+<space>" not in hk:
            config["hotkey"] = hk.replace("+space", "+<space>")
            changed = True
        if changed and not save_config(config):
            logger.warning("Could not persist migrated configuration")
        return config
    except Exception as e:
        print(f"[Config] Error loading config: {e}. Using defaults.")
        return DEFAULT_CONFIG.copy()

def save_config(config: Dict[str, Any]) -> bool:
    cfg_file = get_config_file()
    temp_path = None
    try:
        with _CONFIG_WRITE_LOCK:
            cfg_file.parent.mkdir(parents=True, exist_ok=True)
            _secure_file_permissions(cfg_file.parent, is_dir=True)
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=cfg_file.parent,
                prefix=f".{cfg_file.name}.", suffix=".tmp", delete=False
            ) as f:
                temp_path = Path(f.name)
                json.dump(local_only_config(config), f, indent=2, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, cfg_file)
            _secure_file_permissions(cfg_file, is_dir=False)
        return True
    except Exception as e:
        print(f"[Config] Error saving config: {e}")
        return False
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
