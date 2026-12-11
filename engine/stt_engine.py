"""Feature 1: Offline Faster-Whisper inference with bounded local decoding."""

import io
import os
import sys
import logging
import time
import re
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import List, Optional, Dict, Any, Tuple, Union
import numpy as np

logger = logging.getLogger("FlowPilot.STT")
# Zero-Cloud-Egress: All external cloud speech providers (OpenAI/Groq) are hard-disabled.

# Check if faster-whisper is available for offline transcription
try:
    from faster_whisper import WhisperModel
    import faster_whisper.utils
    HAS_FASTER_WHISPER = True

    # Multi-location fallback hook for Silero VAD assets
    _orig_get_assets = faster_whisper.utils.get_assets_path

    def _robust_get_assets_path() -> str:
        # 1. Try original get_assets_path
        try:
            orig = _orig_get_assets()
            if os.path.isdir(orig) and os.path.isfile(os.path.join(orig, "silero_encoder_v5.onnx")):
                return orig
        except Exception:
            pass

        # 2. Check sys._MEIPASS (PyInstaller bundled internal directory)
        if hasattr(sys, "_MEIPASS"):
            meipass_vad = os.path.join(sys._MEIPASS, "faster_whisper", "assets")
            if os.path.isdir(meipass_vad) and os.path.isfile(os.path.join(meipass_vad, "silero_encoder_v5.onnx")):
                return meipass_vad
            meipass_root = os.path.join(sys._MEIPASS, "assets")
            if os.path.isdir(meipass_root) and os.path.isfile(os.path.join(meipass_root, "silero_encoder_v5.onnx")):
                return meipass_root

        # 3. Check relative to sys.executable directory (for packaged binary)
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates = [
            os.path.join(exe_dir, "_internal", "faster_whisper", "assets"),
            os.path.join(exe_dir, "faster_whisper", "assets"),
            os.path.join(exe_dir, "assets"),
        ]
        for c in candidates:
            if os.path.isdir(c) and os.path.isfile(os.path.join(c, "silero_encoder_v5.onnx")):
                return c

        # 4. Check relative to project root
        proj_root = Path(__file__).resolve().parent.parent
        root_candidate = proj_root / "assets"
        if root_candidate.is_dir() and (root_candidate / "silero_encoder_v5.onnx").is_file():
            return str(root_candidate)

        return _orig_get_assets()

    faster_whisper.utils.get_assets_path = _robust_get_assets_path
    try:
        import faster_whisper.vad
        faster_whisper.vad.get_assets_path = _robust_get_assets_path
        if hasattr(faster_whisper.vad.get_vad_model, "cache_clear"):
            faster_whisper.vad.get_vad_model.cache_clear()
    except Exception:
        pass
except ImportError:
    HAS_FASTER_WHISPER = False

try:
    from engine.language_registry import LanguageRegistry
    from engine.personalization import PersonalizationEngine
    from engine.prompt_budget import PromptBudgetManager
    HAS_REGISTRY = True
except ImportError:
    HAS_REGISTRY = False


_CUDA_DLL_DIR_HANDLES = []


def _candidate_cuda_dll_dirs() -> List[str]:
    """Collect candidate Windows CUDA runtime DLL directories without mutating PATH."""
    dirs: List[str] = []
    seen = set()

    def _add(p: Optional[str]):
        if not p:
            return
        norm = os.path.normcase(os.path.abspath(p))
        if norm not in seen and os.path.isdir(p):
            seen.add(norm)
            dirs.append(p)

    cuda_path = os.environ.get("CUDA_PATH")
    if cuda_path:
        _add(os.path.join(cuda_path, "bin"))

    # A CUDA runtime kept beside the models (FLOWPILOT_MODEL_DIR\cuda-runtime\<lib>\bin) or in
    # the user profile (~\.flowpilot\cuda-runtime\<lib>\bin), so a packaged build can use
    # the GPU without a system-wide CUDA install.
    runtime_roots = [os.path.join(os.path.expanduser("~"), ".flowpilot", "cuda-runtime")]
    model_dir = os.environ.get("FLOWPILOT_MODEL_DIR")
    if model_dir:
        runtime_roots.insert(0, os.path.join(model_dir, "cuda-runtime"))
    for runtime_root in runtime_roots:
        if os.path.isdir(runtime_root):
            _add(runtime_root)
            for entry in sorted(os.listdir(runtime_root)):
                _add(os.path.join(runtime_root, entry, "bin"))

    try:
        import site
        roots = list(site.getsitepackages())
        user_site = site.getusersitepackages()
        if user_site:
            roots.append(user_site)
        for root in roots:
            nv_root = os.path.join(root, "nvidia")
            if os.path.isdir(nv_root):
                for entry in sorted(os.listdir(nv_root)):
                    _add(os.path.join(nv_root, entry, "bin"))
    except Exception:
        pass

    for entry in os.environ.get("PATH", "").split(os.pathsep):
        _add(entry)
    return dirs


#: CUDA 12 runtime libraries CTranslate2 needs for Whisper on the GPU (cuDNN for the encoder).
CUDA_RUNTIME_DLLS = ("cublas64_12.dll", "cublasLt64_12.dll", "cudnn64_9.dll")


def _has_cuda_runtime_libs() -> bool:
    """Load the CUDA 12 cuBLAS and cuDNN runtime DLLs before attempting GPU inference."""
    if sys.platform != "win32":
        return True
    import ctypes

    required_dlls = CUDA_RUNTIME_DLLS
    search_dirs: Optional[List[str]] = None

    for dll_name in required_dlls:
        try:
            ctypes.WinDLL(dll_name)
            continue
        except OSError:
            pass

        if search_dirs is None:
            search_dirs = _candidate_cuda_dll_dirs()
        loaded = False
        for directory in search_dirs:
            candidate = os.path.join(directory, dll_name)
            if not os.path.isfile(candidate):
                continue
            handle = None
            try:
                if hasattr(os, "add_dll_directory"):
                    handle = os.add_dll_directory(directory)
                ctypes.WinDLL(candidate)
                if handle is not None:
                    _CUDA_DLL_DIR_HANDLES.append(handle)
                loaded = True
                break
            except OSError:
                if handle is not None:
                    try:
                        handle.close()
                    except Exception:
                        pass
        if not loaded:
            return False
    return True


#: Minimum voiced audio before a pause checkpoint may be pre-decoded.
#: Below this the prefix is silence (or a click), which Whisper turns into words.
MIN_CHECKPOINT_VOICED_SEC = 0.4

_PROMPT_GLOSSARY_RE = re.compile(r"(?:technical\s+)?glossary(?:\s*&\s*proper\s+nouns)?\s*:\s*(.+)$",
                                 re.IGNORECASE | re.DOTALL)
_ECHO_LABEL_RE = re.compile(r"\s*(?:technical\s+)?glossary(?:\s*&\s*proper\s+nouns)?\s*[:,.]?\s*", re.IGNORECASE)
_ECHO_ITEM_RE = re.compile(r"([^,.]+?)\s*[,.]\s*")


def strip_glossary_echo(text: str, prompt: Optional[str]) -> str:
    """Remove a leading echo of the prompt's glossary ("glossary, GraphQL, ...").

    Whisper treats the prompt as preceding text, and larger models sometimes continue it
    when the recording starts quietly. Only an echo that begins with the glossary label is
    removed, together with the glossary terms that follow it; dictation that merely starts
    with one of the terms is left alone.
    """
    if not text or not prompt:
        return text
    found = _PROMPT_GLOSSARY_RE.search(prompt)
    if not found:
        return text
    terms = {t.strip().rstrip(".").strip().lower() for t in found.group(1).split(",") if t.strip()}
    lead = _ECHO_LABEL_RE.match(text)
    if not lead or not text[:lead.end()].strip():
        return text
    rest = text[lead.end():]
    while rest:
        item = _ECHO_ITEM_RE.match(rest)
        if item and item.group(1).strip().lower() in terms:
            rest = rest[item.end():]
            continue
        if rest.strip().rstrip(".").strip().lower() in terms:
            rest = ""
        break
    return rest.strip()


#: The optional accuracy model. It runs only on an NVIDIA GPU; on the CPU it takes
#: 8-12 s per utterance, so without a usable GPU FlowPilot uses the bundled base model.
ACCURACY_MODEL = "large-v3-turbo"
GPU_ONLY_MODELS = frozenset({ACCURACY_MODEL})
GPU_ONLY_FALLBACK_MODEL = "base"
#: Measured on an RTX 3050 4 GB: same WER as float16, 443 vs 500 ms p50, less GPU memory.
GPU_ONLY_DEFAULT_COMPUTE = "int8_float16"

class STTEngine:
    def __init__(self, config: Dict[str, Any], personalization: Optional[Any] = None):
        self.config = config
        self.personalization = personalization or (PersonalizationEngine() if HAS_REGISTRY else None)
        self.budget_manager = PromptBudgetManager()
        self._local_model: Optional[Any] = None
        self._parakeet: Optional[Any] = None
        self._active_model_size: Optional[str] = None
        self._active_model_target: Optional[str] = None
        self._active_model_key: Optional[str] = None
        self._model_status: str = "unloaded"  # "unloaded" | "ready" | "loading" | "failed"
        self._last_error: Optional[str] = None
        self._request_generation: int = 0
        self._active_inferences: int = 0
        self._model_lock = threading.RLock()
        self._inference_cond = threading.Condition(self._model_lock)
        self._shutdown: bool = False
        self._cuda_failed: bool = False
        self._active_device: Optional[str] = None

    @classmethod
    def get_model_key(cls, model_target: str, device: str = "cpu", compute_type: str = "int8", threads: int = 4) -> str:
        """Derives a deterministic key based on model identity and construction settings."""
        return f"{model_target}:{device}:{compute_type}:{threads}"

    def get_model_status(self) -> Dict[str, Any]:
        """Truthful inspection of requested vs active model identity and lifecycle status."""
        with self._model_lock:
            requested = self.config.get("local_model_size", "base")
            return {
                "requested_size": requested,
                "active_size": self._active_model_size,
                "active_target": self._active_model_target,
                "active_key": self._active_model_key,
                "active_device": self._active_device,
                "status": self._model_status,
                "last_error": self._last_error,
                "active_inferences": self._active_inferences,
                "shutdown": self._shutdown
            }

    @classmethod
    def resolve_model_path(cls, size: str) -> str:
        """
        Resolves local offline Faster-Whisper model weights directory.
        Strictly matches the requested size to avoid returning base weights as small.
        Priority:
        1. FLOWPILOT_MODEL_DIR environment variable
        2. Application bundled models directory (sys._MEIPASS, exe_dir/_internal/models, exe_dir/models)
        3. Project root models/ directory
        4. Fallback to model size name for local offline cache resolution
        """
        size_clean = str(size).strip().lower()

        # 1. FLOWPILOT_MODEL_DIR environment variable
        env_dir = os.environ.get("FLOWPILOT_MODEL_DIR")
        if env_dir and os.path.isdir(env_dir):
            cand = os.path.join(env_dir, f"faster-whisper-{size_clean}")
            if os.path.isdir(cand) and os.path.isfile(os.path.join(cand, "model.bin")):
                return cand
            cand_bare = os.path.join(env_dir, size_clean)
            if os.path.isdir(cand_bare) and os.path.isfile(os.path.join(cand_bare, "model.bin")):
                return cand_bare
            # Only match env_dir directly if its directory name matches size
            dir_name = os.path.basename(os.path.normpath(env_dir)).lower()
            if size_clean in dir_name and os.path.isfile(os.path.join(env_dir, "model.bin")):
                return env_dir

        # 2. Check candidate directories with specific size suffix
        candidates = []
        if hasattr(sys, "_MEIPASS"):
            candidates.append(os.path.join(sys._MEIPASS, "models", f"faster-whisper-{size_clean}"))
            candidates.append(os.path.join(sys._MEIPASS, "models", size_clean))

        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates.extend([
            os.path.join(exe_dir, "_internal", "models", f"faster-whisper-{size_clean}"),
            os.path.join(exe_dir, "_internal", "models", size_clean),
            os.path.join(exe_dir, "models", f"faster-whisper-{size_clean}"),
            os.path.join(exe_dir, "models", size_clean),
        ])

        proj_root = Path(__file__).resolve().parent.parent
        candidates.extend([
            str(proj_root / "models" / f"faster-whisper-{size_clean}"),
            str(proj_root / "models" / size_clean),
        ])

        user_models = Path(os.path.expanduser("~/.flowpilot/models"))
        candidates.extend([
            str(user_models / f"faster-whisper-{size_clean}"),
            str(user_models / size_clean),
        ])

        for c in candidates:
            if os.path.isdir(c) and os.path.isfile(os.path.join(c, "model.bin")):
                return c

        return size_clean

    @classmethod
    def is_model_available(cls, size: str) -> bool:
        """Checks if offline model directory and model.bin exist for the given size."""
        from engine import parakeet_engine
        if size == parakeet_engine.PARAKEET_MODEL_ID:
            return parakeet_engine.find_model() is not None and parakeet_engine.runtime_available()
        resolved = cls.resolve_model_path(size)
        return bool(resolved and os.path.isdir(resolved) and os.path.isfile(os.path.join(resolved, "model.bin")))

    def preload_model(self):
        """Asynchronously preloads local models (Faster-Whisper and specialist ASR) on CPU off the GUI thread."""
        if self.uses_parakeet(str(self.config.get("language") or "").strip().lower()):
            try:
                self._get_parakeet().load()  # Whisper loads later only if another language needs it
                return
            except Exception as e:
                print(f"[STT Warning] Parakeet preload failed; preloading Whisper: {e}")
        try:
            with self._model_lock:
                self._get_local_model()
        except Exception as e:
            print(f"[STT Warning] Whisper preload failed: {e}")

        # Preload specialist ASR (IndicConformer for Tamil) if enabled and active language is Tamil or auto
        current_lang = str(self.config.get("language") or "").strip().lower()
        if self.config.get("use_specialist_asr", True) and current_lang in ("ta", "auto"):
            self.preload_specialist_model("ta")

    def is_specialist_available(self, language: str = "ta") -> bool:
        """Returns True if specialist ASR is enabled and installed locally for the language."""
        if not self.config.get("use_specialist_asr", True):
            return False
        try:
            from engine.onnx_asr.harness import get_specialist_harness
            return get_specialist_harness().is_available(language)
        except Exception:
            return False

    def preload_specialist_model(self, language: str = "ta"):
        """Preloads specialist ASR session in background when language is switched to a specialist language."""
        if not self.config.get("use_specialist_asr", True):
            return

        def _bg_preload():
            try:
                from engine.onnx_asr.harness import get_specialist_harness
                harness = get_specialist_harness()
                if harness.is_available(language):
                    harness._get_session(language)
                    logging.getLogger("FlowPilot.STTEngine").info(f"Preloaded offline ONNX Specialist ASR for '{language}'.")
            except Exception as e:
                logging.getLogger("FlowPilot.STTEngine").warning(f"Specialist ASR preload failed for '{language}': {e}")

        t = threading.Thread(target=_bg_preload, name=f"PreloadSpecialist-{language}", daemon=True)
        t.start()

    def _get_parakeet(self):
        if self._parakeet is None:
            from engine.parakeet_engine import ParakeetEngine
            self._parakeet = ParakeetEngine()
        return self._parakeet

    def uses_parakeet(self, language: Optional[str]) -> bool:
        """English dictation runs on Parakeet when it is the chosen, installed model."""
        from engine.parakeet_engine import PARAKEET_MODEL_ID
        if self.config.get("local_model_size") != PARAKEET_MODEL_ID or language != "en":
            return False
        try:
            return bool(self._get_parakeet().available())
        except Exception:
            return False

    def start_parakeet_stream(self, language: Optional[str]):
        """A Parakeet stream for this dictation, or None when Whisper will transcribe it."""
        if not self.uses_parakeet(language):
            return None
        try:
            return self._get_parakeet().start_stream()
        except Exception as exc:
            logger.warning("Parakeet stream unavailable; Whisper will transcribe: %s", exc)
            return None

    @classmethod
    def gpu_ready(cls) -> bool:
        """True when an NVIDIA GPU and the CUDA 12 cuBLAS/cuDNN runtime are both usable."""
        try:
            import ctranslate2
            if not (hasattr(ctranslate2, "get_cuda_device_count") and ctranslate2.get_cuda_device_count() > 0):
                return False
        except Exception:
            return False
        return bool(_has_cuda_runtime_libs())

    def _resolve_device(self, device: str, compute: str) -> Tuple[str, str]:
        """Pick the device and compute type actually used for the next model load."""
        if device in ("auto", "cuda"):
            try:
                import ctranslate2
                has_gpu = hasattr(ctranslate2, "get_cuda_device_count") and ctranslate2.get_cuda_device_count() > 0
            except Exception:
                has_gpu = False
            if has_gpu and not self._cuda_failed and _has_cuda_runtime_libs():
                return "cuda", ("float16" if compute == "auto" else compute)
            if has_gpu and not self._cuda_failed:
                logger.info("[STT] CUDA GPU detected, but the CUDA 12 cuBLAS/cuDNN runtime DLLs are unavailable; using CPU int8.")
            device = "cpu"
        if device == "cpu" and (compute == "auto" or "float16" in compute):
            compute = "int8"
        return device, compute

    def _get_local_model(self):
        if not HAS_FASTER_WHISPER:
            raise RuntimeError("faster-whisper is not installed. Install the local speech dependencies.")

        with self._model_lock:
            if self._shutdown:
                raise RuntimeError("STTEngine is shut down.")

            requested_size = self.config.get("local_model_size", "base")
            from engine.parakeet_engine import PARAKEET_MODEL_ID
            if requested_size == PARAKEET_MODEL_ID:
                requested_size = GPU_ONLY_FALLBACK_MODEL  # Whisper serves non-English and fallbacks
            if requested_size != "base" and not self.is_model_available(requested_size) and self.is_model_available("base"):
                print(f"[STT] Configured model '{requested_size}' not found locally. Gracefully falling back to bundled 'base'.")
                requested_size = "base"
                self.config["local_model_size"] = "base"
            target_device, target_compute = self._resolve_device(
                self.config.get("device", "cpu"), self.config.get("compute_type", "int8"))
            if (requested_size in GPU_ONLY_MODELS and target_device == "cuda"
                    and self.config.get("compute_type", "int8") == "auto"):
                target_compute = GPU_ONLY_DEFAULT_COMPUTE
            if requested_size in GPU_ONLY_MODELS and target_device != "cuda":
                if not getattr(self, "_gpu_only_fallback_noted", False):
                    self._gpu_only_fallback_noted = True
                    print(f"[STT] '{requested_size}' needs an NVIDIA GPU, which is not usable now; "
                          f"using '{GPU_ONLY_FALLBACK_MODEL}' on the CPU.")
                requested_size = GPU_ONLY_FALLBACK_MODEL
            model_target = self.resolve_model_path(requested_size)

            threads = self.config.get("cpu_threads") or min(8, os.cpu_count() or 4)
            key = self.get_model_key(model_target, target_device, target_compute, threads)

            # If already loaded with matching key and ready, return existing instance
            if self._local_model is not None and self._active_model_key == key and self._model_status == "ready":
                return self._local_model

            # Advance request generation to invalidate any stale in-flight loads
            self._request_generation += 1
            current_gen = self._request_generation
            self._model_status = "loading"
            self._last_error = None

        print(f"[STT] Loading local faster-whisper model '{requested_size}' (resolved: {model_target}) on {target_device.upper()} ({target_compute}, threads={threads})...")
        candidate_model = None
        try:
            # Construct candidate model strictly offline
            candidate_model = WhisperModel(
                model_target,
                device=target_device,
                compute_type=target_compute,
                cpu_threads=threads if target_device == "cpu" else 4,
                local_files_only=True
            )
        except Exception as e:
            if target_device == "cuda":
                self._cuda_failed = True
                print(f"[STT] CUDA acceleration unavailable or failed ({e}). Gracefully falling back to CPU int8...")
                target_device = "cpu"
                target_compute = "int8"
                if requested_size in GPU_ONLY_MODELS:
                    requested_size = GPU_ONLY_FALLBACK_MODEL
                    model_target = self.resolve_model_path(requested_size)
                key = self.get_model_key(model_target, target_device, target_compute, threads)
                try:
                    candidate_model = WhisperModel(
                        model_target,
                        device="cpu",
                        compute_type="int8",
                        cpu_threads=threads,
                        local_files_only=True
                    )
                except Exception as cpu_e:
                    err_msg = (
                        f"[STT Error] Offline Whisper model '{requested_size}' (resolved target: '{model_target}') not found ({cpu_e}). "
                        f"To preserve strict zero-egress offline operation, automatic runtime downloads are disabled. "
                        f"Please pre-provision model weights in models/ or verify ~/.cache/huggingface/hub."
                    )
                    with self._model_lock:
                        self._last_error = err_msg
                        if self._local_model is not None:
                            self._model_status = "ready"
                        else:
                            self._model_status = "failed"
                    raise RuntimeError(err_msg) from cpu_e
            else:
                err_msg = (
                    f"[STT Error] Offline Whisper model '{requested_size}' (resolved target: '{model_target}') not found ({e}). "
                    f"To preserve strict zero-egress offline operation, automatic runtime downloads are disabled. "
                    f"Please pre-provision model weights in models/ or verify ~/.cache/huggingface/hub."
                )
                with self._model_lock:
                    self._last_error = err_msg
                    # If an existing working model is present, keep it active and mark ready; otherwise failed
                    if self._local_model is not None:
                        self._model_status = "ready"
                    else:
                        self._model_status = "failed"
                raise RuntimeError(err_msg) from e

        with self._model_lock:
            # Check if another request generation superseded this one while constructing
            if self._request_generation != current_gen:
                print(f"[STT] Discarding superseded model load for '{requested_size}' (gen {current_gen} != {self._request_generation}).")
                del candidate_model
                if self._local_model is not None:
                    return self._local_model
                raise RuntimeError("Model load request was superseded by a newer configuration.")

            self._local_model = candidate_model
            self._active_model_size = requested_size
            self._active_model_target = model_target
            self._active_model_key = key
            self._active_device = target_device
            self._model_status = "ready"
            self._last_error = None
            logger.info("Local model %s loaded on %s (%s, threads=%s); offline mode.",
                        requested_size, target_device, target_compute, threads)
            return self._local_model

    @contextmanager
    def _acquire_model_session(self):
        """
        Pins model ownership for the full lifecycle of an in-flight transcribe operation,
        including lazy segment iteration, fallback, and cleanup.
        """
        with self._model_lock:
            if self._shutdown:
                raise RuntimeError("STTEngine is shut down.")
            model = self._get_local_model()
            self._active_inferences += 1
        try:
            yield model
        finally:
            with self._model_lock:
                self._active_inferences -= 1
                if self._active_inferences <= 0:
                    self._active_inferences = 0
                    self._inference_cond.notify_all()

    def unload_model(self) -> bool:
        """
        Releases the local Whisper model weights from memory during idle periods.
        Reclaims 500MB-1.5GB of host RAM without shutting down the engine permanently.
        A subsequent transcribe request automatically re-acquires the model.
        """
        released_parakeet = False
        if self._parakeet is not None and getattr(self._parakeet, "_model", None) is not None:
            try:
                self._parakeet.close()  # reloads on the next English dictation
                released_parakeet = True
            except Exception as exc:
                logger.debug("Parakeet unload failed: %s", exc)
        with self._model_lock:
            if self._active_inferences > 0 or self._shutdown:
                return released_parakeet
            if self._local_model is not None:
                del self._local_model
                self._local_model = None
                self._model_status = "unloaded"
                self._active_model_size = None
                self._active_model_target = None
                self._active_model_key = None
                self._active_device = None
                import gc
                gc.collect()
                return True
            return released_parakeet

    def shutdown(self):
        """Releases model ownership and prevents subsequent executions."""
        if self._parakeet is not None:
            try:
                self._parakeet.close()
            except Exception:
                pass
        with self._model_lock:
            self._shutdown = True
            self._model_status = "unloaded"
            self._local_model = None
            self._active_model_key = None
            self._active_model_size = None
            self._active_device = None
            self._inference_cond.notify_all()

    def build_bias_prompt(
        self,
        custom_vocabulary: List[str],
        language: str,
        profile: Optional[str] = None,
        max_prompt_tokens: int = 180,
        include_personalization: bool = True
    ) -> str:
        """
        Builds a tokenizer-bounded phonetic bias prompt for Whisper using LanguageRegistry
        and personal custom dictionary to bias technical terms and multilingual flow.
        Guarantees isolation (scoped terms don't leak) and respects decoder token budget.
        """
        vocab = list(custom_vocabulary)
        if self.personalization and include_personalization:
            # Merge personal dictionary terms scoped to current language & profile
            dict_terms = self.personalization.get_terms_list(language=language, profile=profile)
            for t in dict_terms:
                if t not in vocab:
                    vocab.append(t)

        base_prompt = ""
        if HAS_REGISTRY:
            info = LanguageRegistry.get_language(language) or LanguageRegistry.get_language("auto")
            if info and info.default_bias_prompt:
                base_prompt = info.default_bias_prompt

        if not base_prompt and self.config.get("enable_code_switching", True):
            base_prompt = "Natural conversational flow with accurate multilingual code-switching and correct capitalization."

        bounded_prompt, _, _ = self.budget_manager.build_bounded_prompt(
            language=language,
            base_prompt=base_prompt,
            custom_terms=vocab,
            max_total_tokens=max_prompt_tokens
        )
        return bounded_prompt

    def transcribe(
        self,
        audio_data: Union[bytes, np.ndarray],
        custom_vocabulary: Optional[List[str]] = None,
        task: str = "transcribe",
        language: Optional[str] = None,
        profile: Optional[str] = None
    ) -> Dict[str, Any]:
        mode = self.config.get("engine_mode", "local")
        if mode == "cloud":
            raise RuntimeError(
                "[STT Error] Cloud speech-to-text mode is hard-disabled to guarantee zero network egress. "
                "FlowPilot strictly executes 100% offline speech recognition via local Faster-Whisper."
            )
        vocab = custom_vocabulary or self.config.get("custom_vocabulary", [])
        lang = language if language is not None else self.config.get("language", "auto")

        # Specialist ASR Harness (AI4Bharat IndicConformer for Tamil)
        if lang == "ta" and task != "translate" and self.config.get("use_specialist_asr", True):
            try:
                from engine.onnx_asr.harness import get_specialist_harness
                harness = get_specialist_harness()
                if harness.is_available("ta"):
                    res = harness.transcribe(audio_data, language="ta", custom_vocabulary=vocab)
                    if res and not res.get("error"):
                        return res
            except Exception as e:
                import logging
                logging.getLogger("FlowPilot.STTEngine").warning(f"Specialist ASR failed, falling back to Whisper: {e}")

        if task == "transcribe" and self.uses_parakeet(lang):
            try:
                t0 = time.perf_counter()
                pcm = self._as_pcm16k(audio_data)
                text = self._get_parakeet().transcribe(pcm)
                return {
                    "text": text, "detected_language": "en", "engine": "parakeet_unified_en",
                    "duration": round(len(pcm) / 16000.0, 3),
                    "inference_time_sec": round(time.perf_counter() - t0, 4), "task": task,
                }
            except Exception as e:
                logger.warning("Parakeet failed, falling back to Whisper: %s", e)

        strategy = self.config.get("biasing_strategy", "initial_prompt")

        if strategy == "hotwords":
            # Pass vocabulary terms as hotwords, initial_prompt contains base prompt
            base_prompt = ""
            if HAS_REGISTRY:
                info = LanguageRegistry.get_language(lang) or LanguageRegistry.get_language("auto")
                if info and info.default_bias_prompt:
                    base_prompt = info.default_bias_prompt
            initial_prompt, _, _ = self.budget_manager.build_bounded_prompt(lang, base_prompt, [], 60)

            all_terms = list(vocab)
            if self.personalization:
                for t in self.personalization.get_terms_list(language=lang, profile=profile):
                    if t not in all_terms:
                        all_terms.append(t)
            hotwords = PromptBudgetManager.format_hotwords(all_terms, tokenizer=self.budget_manager.tokenizer)
        elif strategy == "hybrid":
            # Avoid sending same glossary through both mechanisms blindly:
            # Top priority terms go to hotwords, remaining terms + base go to initial_prompt
            all_terms = list(vocab)
            if self.personalization:
                for t in self.personalization.get_terms_list(language=lang, profile=profile):
                    if t not in all_terms:
                        all_terms.append(t)
            hotwords_terms = all_terms[:10]
            prompt_terms = all_terms[10:]
            hotwords = PromptBudgetManager.format_hotwords(hotwords_terms, max_tokens=60,
                tokenizer=self.budget_manager.tokenizer) if hotwords_terms else None
            initial_prompt = self.build_bias_prompt(prompt_terms, lang, profile=profile,
                max_prompt_tokens=120, include_personalization=False)
        else:  # "initial_prompt" (default)
            initial_prompt = self.build_bias_prompt(vocab, lang, profile=profile)
            hotwords = None

        return self._transcribe_local(audio_data, initial_prompt, lang, task=task, hotwords=hotwords)

    @staticmethod
    def _as_pcm16k(audio_data: Union[bytes, np.ndarray]) -> np.ndarray:
        """Mono 16 kHz float32 PCM from an array or WAV bytes."""
        if isinstance(audio_data, np.ndarray):
            return np.ascontiguousarray(audio_data.reshape(-1), dtype=np.float32)
        import soundfile as sf
        audio, sr = sf.read(io.BytesIO(audio_data), dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        if sr != 16000:
            from engine.audio_recorder import resample_audio
            audio = resample_audio(audio, int(sr), 16000)
        return np.ascontiguousarray(audio, dtype=np.float32)

    def _transcribe_local(
        self,
        audio_data: Union[bytes, np.ndarray],
        initial_prompt: str,
        language: str,
        task: str = "transcribe",
        hotwords: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Retry once on CPU when CUDA fails during lazy segment decoding."""
        try:
            return self._transcribe_local_once(audio_data, initial_prompt, language, task, hotwords)
        except RuntimeError as exc:
            gpu_failure = any(token in str(exc).lower() for token in ("cuda", "cublas", "cudnn"))
            with self._model_lock:
                if not gpu_failure or self.config.get("device", "cpu") not in ("auto", "cuda"):
                    raise
                if self._shutdown:
                    raise
                self._cuda_failed = True
                if self._active_device == "cuda":
                    self._local_model = None
                    self._active_model_key = None
                    self._active_model_size = None
                    self._active_model_target = None
                    self._active_device = None
                    self._model_status = "unloaded"
            logger.warning("CUDA decoding failed; retrying this recording once on CPU int8: %s", exc)
            return self._transcribe_local_once(audio_data, initial_prompt, language, task, hotwords)

    def _transcribe_local_once(
        self,
        audio_data: Union[bytes, np.ndarray],
        initial_prompt: str,
        language: str,
        task: str = "transcribe",
        hotwords: Optional[str] = None
    ) -> Dict[str, Any]:
        with self._acquire_model_session() as model:
            # Enforce the combined budget using the actual loaded model's
            # tokenizer, including packaged models and model changes.
            tokenizer = getattr(model, "hf_tokenizer", None)
            budget = PromptBudgetManager(tokenizer=tokenizer)
            initial_prompt, _, _ = budget.build_bounded_prompt(language, initial_prompt, [], 180)
            if hotwords:
                terms = hotwords.split(", ")
                while terms and budget.count(initial_prompt + " " + ", ".join(terms)) > 180:
                    terms.pop()
                hotwords = ", ".join(terms) or None
            if isinstance(audio_data, np.ndarray):
                audio_input = audio_data
            else:
                # Decode in-memory PCM WAV via soundfile to float32 NumPy array
                # Bypasses PyAV decode_audio and avoids metadata_errors argument mismatch
                try:
                    import soundfile as sf
                    audio_input, sr = sf.read(io.BytesIO(audio_data), dtype="float32")
                    if audio_input.ndim > 1:
                        audio_input = np.mean(audio_input, axis=1)
                    if sr != 16000 and len(audio_input) > 0:
                        from engine.audio_recorder import resample_audio
                        audio_input = resample_audio(audio_input, int(sr), 16000)
                except Exception:
                    audio_input = io.BytesIO(audio_data)

            # For translation mode with default English, auto-detect the foreign source language
            if task == "translate" and language == "en":
                whisper_lang = None
            else:
                whisper_lang = None if (language == "auto" or not language) else language

            # Greedy decoding favors latency. Wider beams compare alternative word sequences.
            beam_size = self.config.get("beam_size", 1)
            # Pre-gated dictation audio does not require redundant VAD chunking overhead (~480ms saved)
            vad_filter = self.config.get("vad_filter", False)
            # Whisper's default temperature list retries low-confidence segments.
            # On short speech this can repeatedly generate nonsense for tens
            # of seconds. Keep dictation deterministic and bound generated tokens
            # to the recorded duration, with room for subword-heavy scripts.
            # Dynamically calculate maximum generation headroom to strictly prevent
            # sequence length overflow (Whisper architecture hard limit = 448 tokens).
            duration_sec = len(audio_input) / 16000 if isinstance(audio_input, np.ndarray) else 30.0
            prompt_token_count = budget.count(initial_prompt) if initial_prompt else 0
            safe_max_tokens = max(32, 448 - prompt_token_count - 16)
            max_new_tokens = min(256, safe_max_tokens, max(48, int(duration_sec * 14)))

            try:
                segments, info = model.transcribe(
                    audio_input,
                    beam_size=beam_size,
                    language=whisper_lang,
                    task=task,
                    initial_prompt=initial_prompt,
                    temperature=0.0,
                    max_new_tokens=max_new_tokens,
                    vad_filter=vad_filter,
                    vad_parameters=dict(min_silence_duration_ms=400) if vad_filter else None,
                    hotwords=hotwords
                )
                segment_list = list(segments)
            except Exception as e:
                # Catch sequence length / prompt overflow errors and retry safely
                is_seq_overflow = isinstance(e, ValueError) and any(
                    k in str(e).lower() for k in ("exceed", "max_length", "max_new_tokens")
                )
                if is_seq_overflow:
                    print(f"[STT Warning] Prompt sequence length exceeded ({e}). Retrying with unconstrained tokens...")
                    if not isinstance(audio_input, np.ndarray):
                        audio_input.seek(0)
                    segments, info = model.transcribe(
                        audio_input,
                        beam_size=beam_size,
                        language=whisper_lang,
                        task=task,
                        initial_prompt=initial_prompt[:120] if initial_prompt else None,
                        temperature=0.0,
                        max_new_tokens=None,
                        vad_filter=False,
                    )
                    segment_list = list(segments)
                elif vad_filter:
                    print(f"[STT Warning] Transcribe with vad_filter failed ({e}). Falling back without vad_filter...")
                    if not isinstance(audio_input, np.ndarray):
                        audio_input.seek(0)
                    segments, info = model.transcribe(
                        audio_input,
                        beam_size=beam_size,
                        language=whisper_lang,
                        task=task,
                        initial_prompt=initial_prompt,
                        temperature=0.0,
                        max_new_tokens=max_new_tokens,
                        vad_filter=False,
                        hotwords=hotwords
                    )
                    segment_list = list(segments)
                else:
                    raise e

            full_text = " ".join([segment.text for segment in segment_list]).strip()
            echo_free = strip_glossary_echo(full_text, initial_prompt)
            if echo_free != full_text:
                logger.info("[STT] Removed a prompt glossary echo from the transcript.")
                full_text = echo_free
            detected_language = info.language if hasattr(info, "language") else "unknown"

            return {
                "text": full_text,
                "detected_language": detected_language,
                "engine": "local_faster_whisper",
                "duration": getattr(info, "duration", 0),
                "task": task
            }

    @staticmethod
    def voiced_seconds(audio_16k: np.ndarray, rms_thresh: float = 0.012) -> float:
        """Seconds of 20 ms frames at or above the pause finder's speech threshold."""
        if not isinstance(audio_16k, np.ndarray) or audio_16k.ndim != 1:
            return 0.0
        frame = 320  # 20ms @ 16kHz
        usable = (len(audio_16k) // frame) * frame
        if usable == 0:
            return 0.0
        frames = audio_16k[:usable].reshape(-1, frame)
        rms = np.sqrt(np.mean(frames * frames, axis=1))
        return float(np.count_nonzero(rms >= rms_thresh)) * frame / 16000.0

    @staticmethod
    def find_pause_split_sample(
        audio_16k: np.ndarray,
        min_prefix_sec: float = 2.2,
        min_tail_sec: float = 0.28,
        pause_ms: int = 180,
        rms_thresh: float = 0.012,
    ) -> Optional[int]:
        """Finds the midpoint sample of the latest clean inter-clause pause (>= pause_ms) in 16kHz audio."""
        if not isinstance(audio_16k, np.ndarray) or audio_16k.ndim != 1:
            return None
        sr = 16000
        min_prefix = int(min_prefix_sec * sr)
        min_tail = int(min_tail_sec * sr)
        if len(audio_16k) < min_prefix + min_tail + int((pause_ms / 1000.0) * sr):
            return None

        frame = 320  # 20ms @ 16kHz
        needed_frames = max(2, pause_ms // 20)
        start_sample = min_prefix
        end_sample = len(audio_16k) - min_tail
        num_frames = (end_sample - start_sample) // frame
        if num_frames < needed_frames:
            return None

        segment = audio_16k[start_sample : start_sample + num_frames * frame].reshape(num_frames, frame)
        rms = np.sqrt(np.mean(segment * segment, axis=1))
        quiet = rms < rms_thresh

        run_len = 0
        run_end = -1
        for idx in range(num_frames - 1, -1, -1):
            if quiet[idx]:
                if run_len == 0:
                    run_end = idx
                run_len += 1
            else:
                if run_len >= needed_frames:
                    mid_frame = run_end - (run_len // 2)
                    return start_sample + mid_frame * frame + (frame // 2)
                run_len = 0
        if run_len >= needed_frames:
            mid_frame = run_end - (run_len // 2)
            return start_sample + mid_frame * frame + (frame // 2)
        return None

    def build_pause_prefix_checkpoint(
        self,
        audio_16k: np.ndarray,
        language: Optional[str] = None,
        task: str = "transcribe",
        profile: Optional[str] = None,
        custom_vocabulary: Optional[List[str]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Pre-decodes completed speech clauses up to the latest quiet boundary while recording continues."""
        split_sample = self.find_pause_split_sample(audio_16k)
        if split_sample is None or split_sample <= 0:
            return None
        prefix_audio = np.ascontiguousarray(audio_16k[:split_sample], dtype=np.float32)
        # A late start puts the "pause" inside the leading silence. Whisper decodes
        # a silent prefix as words ("Okay.", "The") that would be prepended to the
        # dictation, so only checkpoint a prefix that holds real speech.
        if self.voiced_seconds(prefix_audio) < MIN_CHECKPOINT_VOICED_SEC:
            return None
        res = self.transcribe(
            prefix_audio,
            custom_vocabulary=custom_vocabulary,
            task=task,
            language=language,
            profile=profile,
        )
        return {
            "split_sample": int(split_sample),
            "prefix_text": (res.get("text") or "").strip(),
            "detected_language": res.get("detected_language", "unknown"),
            "engine": res.get("engine", "local_faster_whisper"),
            "task": task,
        }

    def transcribe_with_checkpoint(
        self,
        full_audio_16k: Union[bytes, np.ndarray],
        checkpoint: Optional[Dict[str, Any]],
        custom_vocabulary: Optional[List[str]] = None,
        task: str = "transcribe",
        language: Optional[str] = None,
        profile: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Finalizes transcription after hotkey release by decoding only the post-checkpoint tail."""
        if (
            checkpoint is None
            or not isinstance(full_audio_16k, np.ndarray)
            or checkpoint.get("task", "transcribe") != task
        ):
            return self.transcribe(
                full_audio_16k,
                custom_vocabulary=custom_vocabulary,
                task=task,
                language=language,
                profile=profile,
            )

        split_sample = int(checkpoint.get("split_sample", 0))
        prefix_text = (checkpoint.get("prefix_text") or "").strip()
        if not prefix_text or split_sample <= 0 or split_sample >= len(full_audio_16k):
            return self.transcribe(
                full_audio_16k,
                custom_vocabulary=custom_vocabulary,
                task=task,
                language=language,
                profile=profile,
            )

        det_lang = checkpoint.get("detected_language", "unknown")
        tail = np.ascontiguousarray(full_audio_16k[split_sample:], dtype=np.float32)

        # A short word or a quiet last syllable can carry a negation or a name.
        # Only skip a tail at the quantization floor of 16-bit capture.
        if np.max(np.abs(tail)) < 1 / 32768:
            return {
                "text": prefix_text,
                "detected_language": det_lang,
                "engine": checkpoint.get("engine", "local_faster_whisper"),
                "duration": round(len(full_audio_16k) / 16000.0, 3),
                "task": task,
                "used_prefix_checkpoint": True,
            }

        if len(tail) < int(0.22 * 16000) or float(np.sqrt(np.mean(tail * tail))) < 0.008:
            return self.transcribe(
                full_audio_16k, custom_vocabulary=custom_vocabulary, task=task,
                language=language, profile=profile,
            )

        eff_lang = language if language is not None else self.config.get("language", "auto")
        if (not eff_lang or eff_lang == "auto") and det_lang and det_lang != "unknown":
            eff_lang = det_lang

        tail_res = self.transcribe(
            tail,
            custom_vocabulary=custom_vocabulary,
            task=task,
            language=eff_lang,
            profile=profile,
        )
        tail_text = (tail_res.get("text") or "").strip()
        joined = f"{prefix_text} {tail_text}".strip() if prefix_text and tail_text else (prefix_text or tail_text)
        return {
            "text": joined,
            "detected_language": tail_res.get("detected_language") or det_lang,
            "engine": tail_res.get("engine") or checkpoint.get("engine", "local_faster_whisper"),
            "duration": round(len(full_audio_16k) / 16000.0, 3),
            "task": task,
            "used_prefix_checkpoint": True,
        }

    def _transcribe_cloud(self, wav_bytes: bytes, initial_prompt: str, language: str) -> Dict[str, Any]:
        raise RuntimeError(
            "Cloud transcription is permanently disabled in compliance with the FlowPilot Zero-Cloud-Egress standard. "
            "All speech inference is executed locally on CPU via faster-whisper."
        )

_GLOBAL_STT_ENGINE = None

def get_stt_engine(config: Optional[Dict[str, Any]] = None) -> "STTEngine":
    global _GLOBAL_STT_ENGINE
    if _GLOBAL_STT_ENGINE is None:
        _GLOBAL_STT_ENGINE = STTEngine(config)
    return _GLOBAL_STT_ENGINE

SpeechToTextEngine = STTEngine
