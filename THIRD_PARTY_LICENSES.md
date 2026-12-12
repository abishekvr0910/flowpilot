# Third-Party Components and License Review

FlowPilot application source is licensed under [MIT](LICENSE). The application also depends on third-party Python packages, native libraries, Qt components, and speech model assets. This page is an **inventory for review**, not a legal opinion or a claim that every notice has been audited in the packaged executable.

The direct runtime dependencies are listed in [pyproject.toml](pyproject.toml) and [requirements.txt](requirements.txt). Important packaged components include PySide6/Qt, faster-whisper, CTranslate2, transcribe.cpp, ONNX Runtime, Silero VAD model assets, sounddevice/PortAudio, soundfile/libsndfile, NumPy, pywin32, pycaw, comtypes, pyperclip, and psutil. The final bundle may contain additional transitive dependencies.

## Packaged Release Candidate Notice Files

The `licenses/` directory contains copies of the notices packaged with each release. `licenses/python/MANIFEST.json` records the versions and SHA-256 hashes of notice files copied from the Python wheels in the build; `scripts/collect_license_notices.py` writes it from PyInstaller's own record of what was bundled. `licenses/native/` holds the notices of native libraries (next two sections). The release ZIP includes this directory at its root. Some native libraries carry further third-party notices inside `_internal/`, including ONNX Runtime and libsndfile; inspect those files in the extracted application too.

- Qt for Python 6.12.0 uses Qt's open source licensing. Copies of LGPLv3 and the GPLv3 terms incorporated by it are in `licenses/qt/`. The Qt libraries are separate DLLs in `_internal/PySide6/`. The unused GPL-only Qt Virtual Keyboard module and unused Qt PDF module are excluded from the packaged build. See [Qt's module license list](https://doc.qt.io/qt-6/licensing.html), [Qt's open source obligations](https://www.qt.io/development/download-open-source), and the [Qt 6.12 third-party code list](https://doc.qt.io/qt-6/licenses-used-in-qt.html) when checking the specific shipped modules and obtaining corresponding source.
- The bundled CTranslate2 `base` model and the optional `small` download are the [Systran faster-whisper-base](https://huggingface.co/Systran/faster-whisper-base) and [faster-whisper-small](https://huggingface.co/Systran/faster-whisper-small) conversions of OpenAI Whisper. Both model cards identify MIT licensing. The original Whisper license copy is in `licenses/models/`.
- Silero VAD's upstream MIT license copy is in `licenses/models/`. The ONNX runtime binaries have their own bundled notices under `_internal/onnxruntime/`.
- AI4Bharat IndicConformer Tamil specialist ASR model (MIT License). Upstream model by AI4Bharat (IIT Madras). License copy is in `licenses/models/AI4Bharat-IndicConformer-LICENSE.txt`.
- CTranslate2 and Hugging Face Tokenizers license copies are in `licenses/python/` because their installed wheels did not contain a separate license file in this build.
- transcribe.cpp 0.6.0 (MIT) runs the optional Parakeet English model. Its Python binding and native libraries (ggml, MIT; miniz, MIT; Silero VAD, MIT) ship in `_internal/transcribe_cpp_native/`, with license copies in `licenses/python/transcribe-cpp-0.6.0/` and `licenses/python/transcribe-cpp-native-0.6.0/`.
- The optional Parakeet Unified EN 0.6B model is not in the installer; it is downloaded on request from [handy-computer/parakeet-unified-en-0.6b-gguf](https://huggingface.co/handy-computer/parakeet-unified-en-0.6b-gguf), a GGUF conversion of [nvidia/parakeet-unified-en-0.6b](https://huggingface.co/nvidia/parakeet-unified-en-0.6b). Licensed by NVIDIA Corporation under the NVIDIA Open Model License; the agreement and the converter's NOTICE are in `licenses/models/NVIDIA-Parakeet-Unified-EN-LICENSE.txt` and `licenses/models/NVIDIA-Parakeet-Unified-EN-NOTICE.txt`.

These files improve the notice set but do not constitute a legal opinion or proof that every nested native dependency has been reviewed. The published general release still requires the artifact-level review below.

## Bundled files that are not open source

These are unmodified upstream binaries that arrive inside Python packages. FlowPilot does not build them. Paths are relative to `_internal/`. Checked against the build of 2026-12-12 (after 3.2.4).

| File | What it is | Terms |
| --- | --- | --- |
| `ctranslate2/cudnn64_9.dll` | NVIDIA cuDNN 9.10.2, for optional NVIDIA GPU use | NVIDIA SDK license agreement: `licenses/native/nvidia-cudnn-9.10.2/` |
| `ctranslate2/ctranslate2.dll` | CTranslate2 is MIT, but this binary has Intel oneMKL compiled in | Intel Simplified Software License: `licenses/native/intel-onemkl/` |
| `ctranslate2/libiomp5md.dll` | Intel OpenMP runtime | Intel End User License Agreement for Developer Tools: `licenses/native/intel-openmp/` |
| `vcruntime140.dll`, `vcruntime140_1.dll`, `msvcp140*.dll`, also in `PySide6/`, `shiboken6/` and `numpy.libs/` | Microsoft Visual C++ runtime | Microsoft Distributable Code; conditions in `licenses/native/python-3.11/` (`crtlicense.txt`) |
| `ucrtbase.dll`, `api-ms-win-*.dll` | Microsoft Universal C Runtime | Microsoft Distributable Code, as above |

The Intel texts come from the current Intel packages on PyPI, because the CTranslate2 package does not include them or name the version it was built with.

## Bundled open-source native libraries

| Library | Where | License | Text |
| --- | --- | --- | --- |
| zlib | Python | Zlib | `licenses/native/zlib/` |
| oneDNN | inside `ctranslate2/ctranslate2.dll` | Apache-2.0 | `licenses/native/onednn/` |
| Python 3.11 | `python3*.dll`, `*.pyd` | PSF-2.0 | `licenses/native/python-3.11/` |
| OpenSSL 3.5 | `libcrypto-3-x64.dll`, `libssl-3-x64.dll` | Apache-2.0 | `licenses/native/openssl-3.5/` |
| libffi | `libffi-8.dll` | MIT | `licenses/native/libffi/` |
| SQLite | `sqlite3.dll` | Public domain | [sqlite.org/copyright](https://www.sqlite.org/copyright.html) |
| Mesa llvmpipe | `PySide6/opengl32sw.dll` | MIT | `licenses/native/mesa/` |
| PortAudio | `_sounddevice_data/` | MIT | `licenses/native/portaudio/` |
| libsndfile | `_soundfile_data/` | LGPL-2.1-or-later | `_internal/_soundfile_data/COPYING` |
| OpenBLAS and LAPACK | `numpy.libs/` | BSD-3-Clause | in NumPy's notice, `licenses/python/` |

**Left out on purpose.** `faster-whisper` depends on PyAV, whose package carries FFmpeg with the GPL x264 and x265 encoders, and `sounddevice` carries PortAudio builds with Steinberg's ASIO SDK. The packaged app uses neither, so the build excludes both and `scripts/package_windows_release.py` refuses a bundle that contains them. FlowPilot 3.2.4 and earlier did ship these files. Running from source installs both packages from PyPI under their own terms.

## Graphical & Companion Assets Attribution

### SondeR-Cat (Optional Companion Sprites)
- **Component:** Pixel cat companion sprite definitions in [`ui/pet_sprites.py`](ui/pet_sprites.py).
- **Upstream Origin:** [Verisonder/SondeR-Cat](https://github.com/Verisonder/SondeR-Cat).
- **License:** [Apache License, Version 2.0](https://www.apache.org/licenses/LICENSE-2.0).
- **Attribution & Notice:** Based on SondeR cat by Verisonder. Copyright 2026 Verisonder. Licensed under Apache-2.0; FlowPilot adapts pixel matrix definitions for native PySide6/QPainter rendering. See the upstream [LICENSE](https://github.com/Verisonder/SondeR-Cat/blob/main/LICENSE) and [NOTICE](https://github.com/Verisonder/SondeR-Cat/blob/main/NOTICE). The upstream name identifies origin; it does not imply endorsement of FlowPilot.

Before distributing a new build:

1. Generate a dependency and model-asset inventory from the **actual packaged artifact**, including versions and sources.
2. Obtain each component's complete license and copyright notice from its installed distribution or upstream project. Do not rely on abbreviated excerpts or assumed license families.
3. Check Qt/PySide6 and other dynamically bundled native libraries against their applicable redistribution requirements with qualified counsel if distributing commercially.
4. Include all required notices with the release, then verify them in the extracted ZIP or installer.
5. Record the reviewed artifact hash and date so the notice set can be tied to one build.

The [published v3.0.2 asset](https://github.com/abishekvr0910/flowpilot/releases/tag/v3.0.2-release) predates this documentation cleanup. Its included notices should be inspected separately before making a compliance claim about that artifact.
