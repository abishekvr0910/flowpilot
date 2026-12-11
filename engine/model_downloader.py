# Feature: Multilingual Model Provisioning & Integrity Verifier
"""
FlowPilot Model Provisioning & Integrity Service.
Manages user-initiated downloading, SHA-256 integrity verification, and directory
provisioning for offline speech recognition models (e.g. faster-whisper-small for Indic languages).
Ensures dictation runtime remains strictly offline (zero cloud egress) by separating
setup-time asset acquisition from real-time speech processing.
"""

import os
import re
import sys
import time
import hashlib
import http.client
import logging
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Callable, Union

logger = logging.getLogger("FlowPilot.ModelDownloader")


@dataclass
class ModelFileSpec:
    name: str
    url: str
    size: int
    sha256: str


MODEL_REGISTRY: Dict[str, List[ModelFileSpec]] = {
    "indicconformer-ta": [
        ModelFileSpec(
            name="model.int8.onnx",
            url="https://github.com/abishekvr0910/flowpilot/releases/download/models-v1/model.int8.onnx",
            size=137677313,
            sha256="b96af48383b0bd4b31014cddf3810e253c89865776264562a88926bfec339b48",
        ),
        ModelFileSpec(
            name="vocab.txt",
            url="https://github.com/abishekvr0910/flowpilot/releases/download/models-v1/vocab.txt",
            size=3042,
            sha256="f5a7955261f7eb7156521eecaf17a89521a507d2b740a3a60a2e6f6fb9b3ad36",
        ),
    ],
    "small": [
        ModelFileSpec(
            name="config.json",
            url="https://huggingface.co/Systran/faster-whisper-small/resolve/main/config.json",
            size=2370,
            sha256="b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828",
        ),
        ModelFileSpec(
            name="model.bin",
            url="https://huggingface.co/Systran/faster-whisper-small/resolve/main/model.bin",
            size=483546902,
            sha256="3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671",
        ),
        ModelFileSpec(
            name="tokenizer.json",
            url="https://huggingface.co/Systran/faster-whisper-small/resolve/main/tokenizer.json",
            size=2203239,
            sha256="fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
        ),
        ModelFileSpec(
            name="vocabulary.txt",
            url="https://huggingface.co/Systran/faster-whisper-small/resolve/main/vocabulary.txt",
            size=459861,
            sha256="34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
        ),
    ],
    "base": [
        ModelFileSpec(
            name="config.json",
            url="https://huggingface.co/Systran/faster-whisper-base/resolve/main/config.json",
            size=2309,
            sha256="56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a",
        ),
        ModelFileSpec(
            name="model.bin",
            url="https://huggingface.co/Systran/faster-whisper-base/resolve/main/model.bin",
            size=145217532,
            sha256="d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9",
        ),
        ModelFileSpec(
            name="tokenizer.json",
            url="https://huggingface.co/Systran/faster-whisper-base/resolve/main/tokenizer.json",
            size=2203239,
            sha256="fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
        ),
        ModelFileSpec(
            name="vocabulary.txt",
            url="https://huggingface.co/Systran/faster-whisper-base/resolve/main/vocabulary.txt",
            size=459861,
            sha256="34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
        ),
    ],
}


def _parakeet_specs() -> List[ModelFileSpec]:
    from engine import parakeet_engine as pe
    return [ModelFileSpec(
        name=pe.MODEL_FILENAME,
        url=f"https://huggingface.co/{pe.MODEL_REPO}/resolve/{pe.MODEL_REVISION}/{pe.MODEL_FILENAME}",
        size=pe.MODEL_BYTES,
        sha256=pe.MODEL_SHA256,
    )]


MODEL_REGISTRY["parakeet-en"] = _parakeet_specs()


def get_model_specs(size: str = "small") -> List[ModelFileSpec]:
    """Returns the expected file specifications for a given model size."""
    size_clean = str(size).strip().lower()
    if size_clean not in MODEL_REGISTRY:
        raise ValueError(f"Unknown or unsupported model size: {size_clean}. Supported: {list(MODEL_REGISTRY.keys())}")
    return MODEL_REGISTRY[size_clean]


def get_total_model_bytes(size: str = "small") -> int:
    """Returns total download size in bytes for the specified model."""
    specs = get_model_specs(size)
    return sum(spec.size for spec in specs)


def compute_file_sha256(path: Union[str, Path], chunk_size: int = 65536) -> str:
    """Computes SHA-256 hash of a local file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(chunk_size):
            h.update(chunk)
    return h.hexdigest().lower()


def get_target_model_dir(size: str = "small") -> Path:
    """
    Determines the appropriate writable target directory for model provisioning.
    Priority:
    1. FLOWPILOT_MODEL_DIR environment variable
    2. Project root models/ directory (if exists and writable, development mode)
    3. User profile ~/.flowpilot/models/ directory (always user-writable)
    """
    size_clean = str(size).strip().lower()
    get_model_specs(size_clean)

    if size_clean.startswith("indicconformer"):
        dir_name = f"indicconformer-{size_clean.split('-')[-1]}"
    elif size_clean == "parakeet-en":
        from engine.parakeet_engine import MODEL_DIR_NAME
        dir_name = MODEL_DIR_NAME
    else:
        dir_name = f"faster-whisper-{size_clean}"

    env_dir = os.environ.get("FLOWPILOT_MODEL_DIR")
    if env_dir:
        p = Path(env_dir)
        if p.name.lower() in (dir_name, size_clean):
            return p
        return p / dir_name

    proj_root = Path(__file__).resolve().parent.parent
    dev_models = proj_root / "models"
    if not (getattr(sys, "frozen", False) or hasattr(sys, "_MEIPASS")) and dev_models.is_dir() and os.access(dev_models, os.W_OK):
        target = dev_models / dir_name
        return target

    user_models = Path(os.path.expanduser("~/.flowpilot/models"))
    user_models.mkdir(parents=True, exist_ok=True)
    return user_models / dir_name


def verify_model_integrity(
    model_dir: Union[str, Path], size: str = "small", check_hashes: bool = True
) -> Tuple[bool, str, Dict[str, bool]]:
    """
    Verifies that all required model files are present, match expected sizes,
    and have valid SHA-256 checksums.

    Returns:
        (is_valid, summary_message, per_file_status)
    """
    target = Path(model_dir)
    if not target.is_dir():
        return False, f"Directory does not exist: {target}", {}

    specs = get_model_specs(size)
    per_file: Dict[str, bool] = {}
    missing_or_corrupt: List[str] = []

    for spec in specs:
        file_path = target / spec.name
        if not file_path.is_file():
            per_file[spec.name] = False
            missing_or_corrupt.append(f"Missing {spec.name}")
            continue

        actual_size = file_path.stat().st_size
        if actual_size != spec.size:
            per_file[spec.name] = False
            missing_or_corrupt.append(f"{spec.name} size mismatch (expected {spec.size}, got {actual_size})")
            continue

        if check_hashes:
            actual_hash = compute_file_sha256(file_path)
            if actual_hash != spec.sha256.lower():
                per_file[spec.name] = False
                missing_or_corrupt.append(f"{spec.name} SHA-256 hash mismatch")
                continue

        per_file[spec.name] = True

    if missing_or_corrupt:
        msg = f"Integrity check failed ({len(missing_or_corrupt)} issues): " + "; ".join(missing_or_corrupt)
        return False, msg, per_file

    return True, f"All {len(specs)} model files verified with valid SHA-256.", per_file


_CONTENT_RANGE_RE = re.compile(r"^bytes\s+(\d+)-(\d+)/(\d+)$", re.IGNORECASE)


def _parse_content_range(header_value: Optional[str]) -> Optional[Tuple[int, int, int]]:
    """Parse an HTTP Content-Range header ('bytes start-end/total') into (start, end, total)."""
    if not header_value:
        return None
    match = _CONTENT_RANGE_RE.match(header_value.strip())
    if not match:
        return None
    start, end, total = int(match.group(1)), int(match.group(2)), int(match.group(3))
    if start <= end < total:
        return start, end, total
    return None


def _validate_download_url(url: str, allow_insecure_loopback: bool = False) -> None:
    """Enforce HTTPS for model downloads, allowing HTTP only on loopback during tests."""
    parsed = urllib.parse.urlsplit(url)
    scheme = (parsed.scheme or "").lower()
    if scheme == "https" and parsed.netloc:
        return
    if allow_insecure_loopback and scheme == "http" and (parsed.hostname or "").lower() in ("127.0.0.1", "localhost"):
        return
    raise ValueError(f"Insecure model URL scheme: {url}")


def download_model(
    size: str = "small",
    target_dir: Optional[Union[str, Path]] = None,
    progress_callback: Optional[Callable[[int, int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    timeout: int = 60,
    max_retries: int = 3,
    _allow_insecure_loopback: bool = False,
) -> Tuple[bool, str, Path]:
    """
    Downloads model files directly to target_dir with resumable HTTP Range support,
    streaming progress, and atomic SHA-256 verification.
    Dictation remains strictly offline; this function is exclusively invoked by explicit
    user onboarding actions.

    Arguments:
        size: "small", "base", or "indicconformer-ta"
        target_dir: Path to directory (resolved automatically if None)
        progress_callback: callback(percent, bytes_downloaded, total_bytes, current_file)
        cancel_check: callable returning True if download was cancelled by user
        timeout: socket timeout in seconds
        max_retries: maximum retry attempts per file on transient errors or mismatched Range

    Returns:
        (success, status_message, target_directory)
    """
    specs = get_model_specs(size)
    dest = Path(target_dir) if target_dir else get_target_model_dir(size)
    dest.mkdir(parents=True, exist_ok=True)
    total_bytes = sum(s.size for s in specs)
    bytes_completed_prior = 0

    # First verify if already complete
    is_valid, msg, _ = verify_model_integrity(dest, size=size, check_hashes=True)
    if is_valid:
        if progress_callback:
            progress_callback(100, total_bytes, total_bytes, "Complete")
        return True, "Model is already present and fully verified.", dest

    logger.info("Starting model download for '%s' into '%s' (total %d bytes)", size, dest, total_bytes)
    attempts = max(1, int(max_retries))

    for spec in specs:
        if cancel_check and cancel_check():
            return False, "Download cancelled by user.", dest

        file_dest = dest / spec.name
        part_dest = dest / f".{spec.name}.part"

        # Check if this individual file is already complete and verified
        if file_dest.is_file() and file_dest.stat().st_size == spec.size:
            if compute_file_sha256(file_dest) == spec.sha256.lower():
                bytes_completed_prior += spec.size
                if progress_callback:
                    pct = int((bytes_completed_prior / total_bytes) * 100)
                    progress_callback(pct, bytes_completed_prior, total_bytes, spec.name)
                continue

        try:
            _validate_download_url(spec.url, allow_insecure_loopback=_allow_insecure_loopback)
        except ValueError as exc:
            err_msg = f"Failed to download {spec.name}: {exc}"
            logger.error(err_msg)
            return False, err_msg, dest

        # Inspect deterministic .part file before starting HTTP requests
        existing_bytes = 0
        if part_dest.is_file():
            existing_bytes = part_dest.stat().st_size
            if existing_bytes == spec.size:
                if compute_file_sha256(part_dest) == spec.sha256.lower():
                    try:
                        part_dest.replace(file_dest)
                    except Exception as exc:
                        part_dest.unlink(missing_ok=True)
                        err_msg = f"Failed to download {spec.name}: {exc}"
                        logger.error(err_msg)
                        return False, err_msg, dest
                    bytes_completed_prior += spec.size
                    if progress_callback:
                        pct = int((bytes_completed_prior / total_bytes) * 100)
                        progress_callback(pct, bytes_completed_prior, total_bytes, spec.name)
                    continue
                part_dest.unlink(missing_ok=True)
                existing_bytes = 0
            elif existing_bytes > spec.size:
                part_dest.unlink(missing_ok=True)
                existing_bytes = 0

        logger.info("Downloading %s (%d bytes, resume_offset=%d) from %s", spec.name, spec.size, existing_bytes, spec.url)
        last_error: Optional[str] = None
        completed_file = False

        for attempt in range(attempts):
            if cancel_check and cancel_check():
                return False, "Download cancelled by user.", dest

            headers = {"User-Agent": "FlowPilot-Model-Downloader/3.2 (Windows; OfflineDictation)"}
            if existing_bytes > 0:
                headers["Range"] = f"bytes={existing_bytes}-"
            req = urllib.request.Request(spec.url, headers=headers)

            try:
                with urllib.request.urlopen(req, timeout=timeout) as response:  # nosec B310
                    raw_status = getattr(response, "status", None)
                    status_code = raw_status if isinstance(raw_status, int) else 200
                    resp_headers = getattr(response, "headers", None) or {}

                    if existing_bytes > 0 and status_code == 206:
                        content_range = resp_headers.get("Content-Range") or resp_headers.get("content-range")
                        parsed = _parse_content_range(content_range)
                        if parsed is None or parsed[0] != existing_bytes or parsed[2] != spec.size:
                            logger.warning(
                                "Unexpected Content-Range %r for %s (expected start=%d, total=%d); restarting from 0",
                                content_range, spec.name, existing_bytes, spec.size,
                            )
                            part_dest.unlink(missing_ok=True)
                            existing_bytes = 0
                            last_error = f"Invalid Content-Range for {spec.name}: {content_range}"
                            continue
                        open_mode = "ab"
                        downloaded_file_bytes = existing_bytes
                    else:
                        cl_raw = resp_headers.get("Content-Length") or resp_headers.get("content-length")
                        if cl_raw is not None and str(cl_raw).strip().isdigit():
                            if int(str(cl_raw).strip()) > spec.size:
                                part_dest.unlink(missing_ok=True)
                                err_msg = (
                                    f"Oversized response for {spec.name}: "
                                    f"expected {spec.size} bytes, server advertised {cl_raw}"
                                )
                                logger.error(err_msg)
                                return False, err_msg, dest
                        open_mode = "wb"
                        downloaded_file_bytes = 0

                    with open(part_dest, open_mode) as out_f:
                        while True:
                            if cancel_check and cancel_check():
                                return False, "Download cancelled by user.", dest

                            chunk = response.read(65536)
                            if not chunk:
                                break
                            if downloaded_file_bytes + len(chunk) > spec.size:
                                out_f.close()
                                part_dest.unlink(missing_ok=True)
                                err_msg = (
                                    f"Oversized payload for {spec.name}: "
                                    f"exceeded expected {spec.size} bytes"
                                )
                                logger.error(err_msg)
                                return False, err_msg, dest

                            out_f.write(chunk)
                            downloaded_file_bytes += len(chunk)

                            if progress_callback:
                                current_total = bytes_completed_prior + downloaded_file_bytes
                                pct = min(99, int((current_total / total_bytes) * 100))
                                progress_callback(pct, current_total, total_bytes, spec.name)

                            if cancel_check and cancel_check():
                                return False, "Download cancelled by user.", dest

                if downloaded_file_bytes < spec.size:
                    existing_bytes = downloaded_file_bytes
                    last_error = f"Incomplete download for {spec.name} ({downloaded_file_bytes}/{spec.size} bytes)"
                    logger.warning("%s (attempt %d/%d)", last_error, attempt + 1, attempts)
                    continue

                # Verify full SHA-256 checksum before promoting .part -> final file
                actual_hash = compute_file_sha256(part_dest)
                if actual_hash != spec.sha256.lower():
                    part_dest.unlink(missing_ok=True)
                    err_msg = f"Checksum verification failed for {spec.name} (expected {spec.sha256}, got {actual_hash})"
                    logger.error(err_msg)
                    return False, err_msg, dest

                try:
                    part_dest.replace(file_dest)
                except Exception as exc:
                    part_dest.unlink(missing_ok=True)
                    err_msg = f"Failed to download {spec.name}: {exc}"
                    logger.error(err_msg)
                    return False, err_msg, dest

                bytes_completed_prior += spec.size
                completed_file = True
                break

            except urllib.error.HTTPError as http_err:
                try:
                    http_err.close()
                except Exception:
                    pass
                if http_err.code == 416 and existing_bytes > 0:
                    logger.warning("HTTP 416 for %s at offset %d; restarting from 0", spec.name, existing_bytes)
                    part_dest.unlink(missing_ok=True)
                    existing_bytes = 0
                    last_error = f"HTTP 416 for {spec.name}"
                    continue
                err_msg = f"Failed to download {spec.name}: HTTP {http_err.code} {http_err.reason}"
                if 500 <= http_err.code < 600 and attempt + 1 < attempts:
                    last_error = err_msg
                    time.sleep(min(1.5, 0.25 * (attempt + 1)))
                    continue
                logger.error(err_msg)
                return False, err_msg, dest

            except (urllib.error.URLError, TimeoutError, OSError, http.client.IncompleteRead) as exc:
                existing_bytes = part_dest.stat().st_size if part_dest.is_file() else 0
                last_error = f"Failed to download {spec.name}: {exc}"
                if attempt + 1 < attempts:
                    logger.warning("Transient error downloading %s (attempt %d/%d, saved %d bytes): %s",
                                   spec.name, attempt + 1, attempts, existing_bytes, exc)
                    time.sleep(min(1.5, 0.25 * (attempt + 1)))
                    continue
                logger.error(last_error)
                return False, last_error, dest

            except Exception as exc:
                part_dest.unlink(missing_ok=True)
                err_msg = f"Failed to download {spec.name}: {exc}"
                logger.error(err_msg)
                return False, err_msg, dest

        if not completed_file:
            err_msg = last_error or f"Failed to download {spec.name} after {attempts} attempts"
            logger.error(err_msg)
            return False, err_msg, dest

    # Final holistic verification
    is_valid, msg, _ = verify_model_integrity(dest, size=size, check_hashes=True)
    if is_valid:
        if progress_callback:
            progress_callback(100, total_bytes, total_bytes, "Complete")
        logger.info("Model '%s' successfully provisioned and verified at %s", size, dest)
        return True, "Model successfully downloaded and verified.", dest

    return False, f"Post-download verification failed: {msg}", dest


# Optional Qt Worker for background execution in GUI
try:
    from PySide6.QtCore import QCoreApplication, QThread, Signal

    _ACTIVE_DOWNLOAD_WORKERS = set()
    _SHUTDOWN_HOOK_INSTALLED = False

    def _stop_active_downloads():
        workers = tuple(_ACTIVE_DOWNLOAD_WORKERS)
        for worker in workers:
            worker.cancel()
        for worker in workers:
            worker.wait(11000)

    class ModelDownloadWorker(QThread):
        """Asynchronous background worker for downloading Whisper models in PySide6."""

        progress = Signal(int, int, int, str)  # percent, downloaded_bytes, total_bytes, filename
        download_finished = Signal(bool, str, str)  # success, message, target_dir

        def __init__(self, size: str = "small", target_dir: Optional[Union[str, Path]] = None, parent=None):
            # The dialog can close while an HTTPS read is in progress.
            super().__init__(None)
            self.size = size
            self.target_dir = target_dir
            self._cancelled = False
            self.finished.connect(lambda: _ACTIVE_DOWNLOAD_WORKERS.discard(self))

        def start(self, priority=QThread.InheritPriority):
            global _SHUTDOWN_HOOK_INSTALLED
            _ACTIVE_DOWNLOAD_WORKERS.add(self)
            app = QCoreApplication.instance()
            if app is not None and not _SHUTDOWN_HOOK_INSTALLED:
                app.aboutToQuit.connect(_stop_active_downloads)
                _SHUTDOWN_HOOK_INSTALLED = True
            try:
                super().start(priority)
            except Exception:
                _ACTIVE_DOWNLOAD_WORKERS.discard(self)
                raise

        def cancel(self):
            self._cancelled = True

        def run(self):
            def cancel_check():
                return self._cancelled

            def on_progress(pct, done, total, fname):
                self.progress.emit(pct, done, total, fname)

            try:
                success, message, dest = download_model(
                    size=self.size,
                    target_dir=self.target_dir,
                    progress_callback=on_progress,
                    cancel_check=cancel_check,
                    timeout=10,
                )
            except Exception as exc:
                logger.exception("Model download worker failed")
                success, message, dest = False, f"Model download failed: {exc}", self.target_dir or ""
            self.download_finished.emit(success, message, str(dest))

except ImportError:
    ModelDownloadWorker = None
