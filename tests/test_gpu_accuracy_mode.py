"""GPU accuracy mode: large-v3-turbo on an NVIDIA GPU, never on the CPU.

Pins that an explicit CUDA device loads the CUDA runtime the same way "auto" does,
that the runtime check covers cuDNN (Whisper's encoder needs it on the GPU), and that
the accuracy model falls back to the bundled base model whenever the GPU is not usable,
because on the CPU it takes 8-12 s per utterance.
"""

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("FLOWPILOT_HEADLESS", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pytest

import engine.stt_engine as stt
from engine.stt_engine import ACCURACY_MODEL, GPU_ONLY_MODELS, STTEngine


def fake_model(device, fail_with=None):
    def transcribe(audio, **kwargs):
        def segments():
            if fail_with:
                raise RuntimeError(fail_with)
            yield SimpleNamespace(text=f"decoded on {device}")
        return segments(), SimpleNamespace(language="en", duration=1.0)
    return SimpleNamespace(transcribe=transcribe, hf_tokenizer=None)


class Loads:
    """Records each WhisperModel construction as (model folder name, device, compute)."""

    def __init__(self, cuda_construct_error=None, cuda_decode_error=None):
        self.calls = []
        self.cuda_construct_error = cuda_construct_error
        self.cuda_decode_error = cuda_decode_error

    def __call__(self, target, **kwargs):
        self.calls.append((os.path.basename(str(target)), kwargs["device"], kwargs["compute_type"]))
        if kwargs["device"] == "cuda" and self.cuda_construct_error:
            raise RuntimeError(self.cuda_construct_error)
        return fake_model(kwargs["device"], self.cuda_decode_error if kwargs["device"] == "cuda" else None)


@pytest.fixture()
def models_on_disk(monkeypatch):
    def resolve(cls, size):
        return f"models/faster-whisper-{size}"
    monkeypatch.setattr(STTEngine, "resolve_model_path", classmethod(resolve))
    monkeypatch.setattr(STTEngine, "is_model_available", classmethod(lambda cls, size: True))


def run(config, loads, cuda_devices=1, runtime=True):
    with patch("ctranslate2.get_cuda_device_count", return_value=cuda_devices), \
         patch("engine.stt_engine._has_cuda_runtime_libs", return_value=runtime) as probe, \
         patch("engine.stt_engine.WhisperModel", side_effect=loads):
        engine = STTEngine(dict(config), personalization=object())
        text = engine._transcribe_local(np.zeros(16000, dtype=np.float32), "", "en")["text"]
    return engine, text, probe


def test_accuracy_model_is_turbo_and_gpu_only():
    assert ACCURACY_MODEL == "large-v3-turbo"
    assert ACCURACY_MODEL in GPU_ONLY_MODELS


def test_explicit_cuda_loads_the_runtime_before_using_the_gpu(models_on_disk):
    loads = Loads()
    engine, text, probe = run({"local_model_size": "base", "device": "cuda", "compute_type": "auto"}, loads)
    assert probe.called
    assert loads.calls == [("faster-whisper-base", "cuda", "float16")]
    assert text == "decoded on cuda"


def test_explicit_cuda_without_the_runtime_uses_the_cpu(models_on_disk):
    loads = Loads()
    run({"local_model_size": "small", "device": "cuda", "compute_type": "int8_float16"}, loads, runtime=False)
    assert loads.calls == [("faster-whisper-small", "cpu", "int8")]


def test_turbo_defaults_to_int8_float16_on_the_gpu(models_on_disk):
    # Measured on an RTX 3050 4 GB: 443 ms vs 500 ms p50 for float16, same WER, less memory.
    loads = Loads()
    run({"local_model_size": ACCURACY_MODEL, "device": "auto", "compute_type": "auto"}, loads)
    assert loads.calls == [("faster-whisper-large-v3-turbo", "cuda", "int8_float16")]


def test_turbo_runs_on_the_gpu_when_it_is_ready(models_on_disk):
    loads = Loads()
    engine, text, _ = run({"local_model_size": ACCURACY_MODEL, "device": "auto", "compute_type": "int8_float16"}, loads)
    assert loads.calls == [("faster-whisper-large-v3-turbo", "cuda", "int8_float16")]
    assert engine.get_model_status()["active_device"] == "cuda"


@pytest.mark.parametrize("cuda_devices,runtime", [(0, True), (1, False)])
def test_turbo_without_a_usable_gpu_falls_back_to_base_on_cpu(models_on_disk, cuda_devices, runtime):
    loads = Loads()
    config = {"local_model_size": ACCURACY_MODEL, "device": "auto", "compute_type": "auto"}
    engine, text, _ = run(config, loads, cuda_devices=cuda_devices, runtime=runtime)
    assert loads.calls == [("faster-whisper-base", "cpu", "int8")]
    # The choice is kept, so the next start on a working GPU uses turbo again.
    assert engine.config["local_model_size"] == ACCURACY_MODEL


def test_turbo_on_a_cpu_only_setting_falls_back_to_base(models_on_disk):
    loads = Loads()
    run({"local_model_size": ACCURACY_MODEL, "device": "cpu", "compute_type": "int8"}, loads)
    assert loads.calls == [("faster-whisper-base", "cpu", "int8")]


def test_turbo_gpu_load_failure_falls_back_to_base_not_turbo_on_cpu(models_on_disk):
    loads = Loads(cuda_construct_error="CUDA failed with error out of memory")
    engine, text, _ = run({"local_model_size": ACCURACY_MODEL, "device": "auto", "compute_type": "auto"}, loads)
    assert loads.calls == [("faster-whisper-large-v3-turbo", "cuda", "int8_float16"),
                           ("faster-whisper-base", "cpu", "int8")]
    assert text == "decoded on cpu"


def test_turbo_gpu_decode_failure_retries_with_base_on_cpu(models_on_disk):
    loads = Loads(cuda_decode_error="Library cudnn_cnn64_9.dll is not found")
    engine, text, _ = run({"local_model_size": ACCURACY_MODEL, "device": "auto", "compute_type": "auto"}, loads)
    assert loads.calls == [("faster-whisper-large-v3-turbo", "cuda", "int8_float16"),
                           ("faster-whisper-base", "cpu", "int8")]
    assert text == "decoded on cpu"


def test_runtime_check_requires_cudnn_as_well_as_cublas():
    import ctypes

    def only_cublas(name):
        if "cudnn" in name:
            raise OSError("missing cudnn")
        return object()

    with patch("engine.stt_engine.sys.platform", "win32"), \
         patch("engine.stt_engine._candidate_cuda_dll_dirs", return_value=[]), \
         patch.object(ctypes, "WinDLL", side_effect=only_cublas):
        assert stt._has_cuda_runtime_libs() is False
    assert "cudnn64_9.dll" in stt.CUDA_RUNTIME_DLLS


def test_runtime_folder_next_to_the_models_is_searched(tmp_path, monkeypatch):
    runtime_bin = tmp_path / "cuda-runtime" / "cublas" / "bin"
    runtime_bin.mkdir(parents=True)
    monkeypatch.setenv("FLOWPILOT_MODEL_DIR", str(tmp_path))
    dirs = [os.path.normcase(os.path.abspath(d)) for d in stt._candidate_cuda_dll_dirs()]
    assert os.path.normcase(os.path.abspath(runtime_bin)) in dirs


def test_runtime_folder_in_the_user_profile_is_searched(tmp_path, monkeypatch):
    runtime_bin = tmp_path / ".flowpilot" / "cuda-runtime" / "cudnn" / "bin"
    runtime_bin.mkdir(parents=True)
    monkeypatch.delenv("FLOWPILOT_MODEL_DIR", raising=False)
    monkeypatch.setattr(stt.os.path, "expanduser", lambda p: p.replace("~", str(tmp_path), 1))
    dirs = [os.path.normcase(os.path.abspath(d)) for d in stt._candidate_cuda_dll_dirs()]
    assert os.path.normcase(os.path.abspath(runtime_bin)) in dirs


@pytest.mark.parametrize("devices,runtime,expected", [(0, True, False), (1, False, False), (1, True, True)])
def test_gpu_ready_needs_a_device_and_the_runtime(devices, runtime, expected):
    with patch("ctranslate2.get_cuda_device_count", return_value=devices), \
         patch("engine.stt_engine._has_cuda_runtime_libs", return_value=runtime):
        assert STTEngine.gpu_ready() is expected


# -- Settings ----------------------------------------------------------------

@pytest.fixture()
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _settings(qapp, config, turbo_installed, gpu, tmp_path):
    from engine.personalization import PersonalizationEngine
    from ui.settings_dialog import SettingsDialog
    real_available = STTEngine.is_model_available.__func__

    def available(cls, size):
        if size == ACCURACY_MODEL:
            return turbo_installed
        return real_available(cls, size)

    saved = []
    with patch.object(STTEngine, "is_model_available", classmethod(available)), \
         patch.object(STTEngine, "gpu_ready", classmethod(lambda cls: gpu)):
        dialog = SettingsDialog(dict(config), on_save=saved.append,
                                personalization=PersonalizationEngine(storage_path=tmp_path / "p.json"))
    dialog.saved = saved
    return dialog


def _turbo_index(dialog):
    for i in range(dialog.combo_model.count()):
        if ACCURACY_MODEL in dialog.combo_model.itemText(i):
            return i
    return -1


def test_settings_offers_accuracy_mode_when_gpu_and_model_are_ready(qapp, tmp_path):
    from engine.config import DEFAULT_CONFIG
    dialog = _settings(qapp, DEFAULT_CONFIG, turbo_installed=True, gpu=True, tmp_path=tmp_path)
    idx = _turbo_index(dialog)
    assert idx >= 0
    item = dialog.combo_model.model().item(idx)
    assert item.isEnabled()
    dialog.combo_model.setCurrentIndex(idx)
    dialog._model_chosen_by_user = True
    with patch.object(type(dialog), "_test_current_hotkey", return_value=True), \
         patch("ui.settings_dialog.QMessageBox.information"):
        dialog._save_settings()
    assert dialog.saved and dialog.saved[-1]["local_model_size"] == ACCURACY_MODEL


@pytest.mark.parametrize("installed,gpu", [(True, False), (False, True)])
def test_settings_disables_accuracy_mode_until_it_can_run(qapp, installed, gpu, tmp_path):
    from engine.config import DEFAULT_CONFIG
    dialog = _settings(qapp, DEFAULT_CONFIG, turbo_installed=installed, gpu=gpu, tmp_path=tmp_path)
    idx = _turbo_index(dialog)
    assert idx >= 0
    assert not dialog.combo_model.model().item(idx).isEnabled()


def test_settings_shows_turbo_as_current_when_configured(qapp, tmp_path):
    from engine.config import DEFAULT_CONFIG
    dialog = _settings(qapp, dict(DEFAULT_CONFIG, local_model_size=ACCURACY_MODEL), turbo_installed=True, gpu=True,
                       tmp_path=tmp_path)
    assert ACCURACY_MODEL in dialog.combo_model.currentText()


if __name__ == "__main__":
    sys.exit(int(pytest.main([__file__, "-q"])))
