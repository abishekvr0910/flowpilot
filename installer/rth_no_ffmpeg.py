"""PyInstaller runtime hook: run without PyAV (FFmpeg) and without PortAudio's ASIO build.

``faster_whisper.audio`` imports PyAV at module level, but only uses it to decode audio
*files*. The packaged app always hands Whisper decoded samples, so PyAV and the FFmpeg,
x264 and x265 libraries it carries are left out of the bundle. This hook registers an
empty ``av`` module so that the import succeeds, and any use of it fails with a clear error.

Running from source does not use this hook; there PyAV is installed and works as usual.
"""

import os
import sys
import types


class _MissingPyAV(types.ModuleType):
    def __getattr__(self, name: str):
        if name.startswith("__"):
            raise AttributeError(name)
        raise RuntimeError("This build reads WAV, FLAC, OGG and MP3 audio only; it has no FFmpeg decoder.")


sys.modules.setdefault("av", _MissingPyAV("av"))

# With this variable set, sounddevice loads the ASIO library, which is not in the bundle.
os.environ.pop("SD_ENABLE_ASIO", None)
