"""Feature 28: Shared input choices that preserve unavailable selections."""
import logging
from engine.audio_devices import (
    get_audio_input_devices, build_device_selection, resolve_audio_input,
    DeviceResolutionStatus,
)

logger = logging.getLogger("FlowPilot.AudioInputPicker")


#: Raw driver endpoints: every microphone also appears here a second time, often as
#: "Input (@System32\drivers\...)", and several cannot be opened while Windows uses them.
_RAW_HOST_API = "Windows WDM-KS"


def _listed_devices(devices, selected_index):
    """Hide raw duplicates when friendlier entries exist; keep the one in use."""
    friendly = [d for d in devices if d["host_api"] != _RAW_HOST_API]
    if not friendly:
        return devices
    return [d for d in devices if d["host_api"] != _RAW_HOST_API or d["index"] == selected_index]


def populate_audio_inputs(combo, config):
    """Populate without silently replacing a saved identity with the default."""
    devices = get_audio_input_devices()
    selection = config.get("audio_input_selection")
    if "audio_input_selection" not in config:
        selection = build_device_selection(config.get("audio_device_index", config.get("mic_device")), devices)
    combo.clear()
    combo.addItem("Windows System Default Recording Device", {"mode": "default"})
    is_default = selection == {"mode": "default"}
    resolution = None if is_default else resolve_audio_input(selection, devices=devices)
    resolved = resolution is not None and resolution.status == DeviceResolutionStatus.RESOLVED
    listed = _listed_devices(devices, resolution.device_index if resolved else None)
    for device in listed:
        payload = build_device_selection(device["index"], devices)
        name = " ".join(str(device["name"]).split())
        combo.addItem(f"{name} [{device['host_api']}]", payload)
    if is_default:
        combo.setCurrentIndex(0)
        return
    if resolved:
        for index, device in enumerate(listed, 1):
            if device["index"] == resolution.device_index:
                combo.setCurrentIndex(index)
                return
    name = selection.get("name", "Saved microphone") if isinstance(selection, dict) else "Saved microphone"
    combo.addItem(f"[Unavailable: {resolution.status.value}] {name}. Select an input.", selection or {"mode": "unresolved"})
    combo.setCurrentIndex(combo.count() - 1)
