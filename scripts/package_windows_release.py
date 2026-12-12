"""Feature 13: Package and verify an offline Windows release candidate."""

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Optional
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent.parent
REQUIRED_ROOT_FILES = ("LICENSE", "THIRD_PARTY_LICENSES.md", "PRIVACY.md", "README.md")
REQUIRED_NOTICES = (
    "licenses/qt/LGPL-3.0-only.txt",
    "licenses/qt/GPL-3.0-only.txt",
    "licenses/models/OpenAI-Whisper-LICENSE.txt",
    "licenses/models/Silero-VAD-LICENSE.txt",
    "licenses/models/AI4Bharat-IndicConformer-LICENSE.txt",
    "licenses/models/NVIDIA-Parakeet-Unified-EN-LICENSE.txt",
    "licenses/models/NVIDIA-Parakeet-Unified-EN-NOTICE.txt",
    "licenses/companions/SondeR-Cat-LICENSE.txt",
    "licenses/companions/SondeR-Cat-NOTICE.txt",
    "licenses/python/MANIFEST.json",
    "licenses/native/nvidia-cudnn-9.10.2/LICENSE.txt",
    "licenses/native/intel-onemkl/LICENSE.txt",
    "licenses/native/intel-openmp/LICENSE.txt",
    "licenses/native/python-3.11/crtlicense.txt",
)
FORBIDDEN = ("wispr_renderer", "wispr_bridge", "flow.sqlite", "access_token", ".env", "private/")
UNUSED_QT = ("qt6virtualkeyboard.dll", "qtvirtualkeyboardplugin.dll", "qt6pdf.dll", "qpdf.dll")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().upper()


def unwanted_native_files(names: list) -> list:
    """Bundle members from PyAV (FFmpeg, GPL x264/x265) or PortAudio's ASIO builds."""
    return [name for name in names
            if name.startswith(("FlowPilot/_internal/av/", "FlowPilot/_internal/av.libs/"))
            or name.lower().endswith("-asio.dll")]


def package(bundle: Path, archive: Path) -> dict:
    bundle = bundle.resolve()
    archive = archive.resolve()
    release_root = (ROOT / "dist").resolve()
    if not bundle.is_relative_to(release_root) or not archive.is_relative_to(release_root):
        raise ValueError("Bundle and archive must stay inside dist/")
    if archive.is_relative_to(bundle):
        raise ValueError("Archive must not be inside the bundle being packaged")
    if not (bundle / "FlowPilot.exe").is_file():
        raise FileNotFoundError("The bundle has no FlowPilot.exe")
    if archive.exists():
        raise FileExistsError(f"Refusing to replace existing archive: {archive}")

    entries = [(path, "FlowPilot/" + path.relative_to(bundle).as_posix())
               for path in sorted(bundle.rglob("*")) if path.is_file()]
    entries.extend((ROOT / name, name) for name in REQUIRED_ROOT_FILES)
    entries.extend((path, path.relative_to(ROOT).as_posix())
                   for path in sorted((ROOT / "licenses").rglob("*")) if path.is_file())
    names = [name for _, name in entries]
    if len(names) != len(set(names)):
        raise ValueError("Duplicate ZIP member names")
    if any(any(term in name.lower() for term in FORBIDDEN) for name in names):
        raise ValueError("Forbidden competitor, credential, or private path")
    if any(Path(name).name.lower() in UNUSED_QT for name in names):
        raise ValueError("Unused Qt module remains in the bundle")
    if unwanted_native_files(names):
        raise ValueError(f"FFmpeg or ASIO files are in the bundle: {unwanted_native_files(names)[:3]}")
    if not set(REQUIRED_NOTICES).issubset(names):
        raise ValueError("Required license notice is missing")
    if not all(path.is_file() for path, _ in entries):
        raise FileNotFoundError("A release notice or documentation file is missing")

    archive.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(archive, "w", compression=ZIP_DEFLATED, compresslevel=6, allowZip64=True) as zipped:
        for source, name in entries:
            zipped.write(source, name)

    with ZipFile(archive) as zipped:
        bad = zipped.testzip()
        if bad is not None:
            raise ValueError(f"ZIP CRC failed: {bad}")
        executable_hash = hashlib.sha256(zipped.read("FlowPilot/FlowPilot.exe")).hexdigest().upper()
    if executable_hash != sha256_file(bundle / "FlowPilot.exe"):
        raise ValueError("Embedded executable differs from the tested bundle")

    return {
        "archive": str(archive),
        "archive_bytes": archive.stat().st_size,
        "archive_sha256": sha256_file(archive),
        "executable_bytes": (bundle / "FlowPilot.exe").stat().st_size,
        "executable_sha256": executable_hash,
        "members": len(names),
        "notice_files": sum(name.startswith("licenses/") for name in names),
        "crc_passed": True,
    }


def find_signtool() -> Optional[Path]:
    """Finds signtool.exe in PATH or standard Windows SDK install locations."""
    import shutil
    which_path = shutil.which("signtool.exe") or shutil.which("signtool")
    if which_path:
        return Path(which_path)
    sdk_roots = (
        Path("C:/Program Files (x86)/Windows Kits/10/bin"),
        Path("C:/Program Files (x86)/Microsoft Visual Studio/Shared/NuGetPackages/microsoft.windows.sdk.buildtools"),
    )
    for sdk_root in sdk_roots:
        if sdk_root.is_dir():
            candidates = []
            for pattern in ("*/x64/signtool.exe", "*/bin/*/x64/signtool.exe"):
                candidates.extend(sdk_root.glob(pattern))
            for candidate in sorted(set(candidates), reverse=True):
                if candidate.is_file():
                    return candidate
    return None


def get_authenticode_status(target_path: Path) -> str:
    """Return the Windows Authenticode signature status string for target_path."""
    path = Path(target_path)
    if not path.is_file():
        return "NotSigned"
    env = os.environ.copy()
    env["FLOWPILOT_SIG_TARGET"] = str(path.resolve())
    try:
        res = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "$sig = Get-AuthenticodeSignature -LiteralPath $env:FLOWPILOT_SIG_TARGET; Write-Output $sig.Status.ToString()",
            ],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except Exception:
        return "Unknown"
    if res.returncode != 0:
        return "Unknown"
    lines = (res.stdout or "").strip().splitlines()
    return lines[-1].strip() if lines else "Unknown"


def sign_executable(
    executable_path: Path,
    cert_path: Optional[Path] = None,
    cert_password: Optional[str] = None,
    thumbprint: Optional[str] = None,
    subject: Optional[str] = None,
    cert_store: str = "My",
    use_machine_store: bool = False,
    signtool_path: Optional[Path] = None,
    timestamp_url: str = "http://timestamp.digicert.com"
) -> dict:
    """Signs the Windows executable using signtool.exe if a certificate or thumbprint is provided."""
    has_cert_file = bool(cert_path and cert_path.is_file())
    has_thumbprint = bool(thumbprint and thumbprint.strip())
    has_subject = bool(subject and subject.strip())

    if not (has_cert_file or has_thumbprint or has_subject):
        return {
            "signed": False,
            "status": "UNSIGNED_PILOT",
            "message": "No code signing certificate supplied; binary remains unsigned (Windows SmartScreen warning expected in pilot)."
        }
    tool = signtool_path or find_signtool()
    if not tool or not tool.is_file():
        return {
            "signed": False,
            "status": "SIGNTOOL_MISSING",
            "message": "signtool.exe not found in PATH or Windows Kits. Install Windows SDK to enable Authenticode signing."
        }
    cmd = [
        str(tool), "sign", "/fd", "SHA256",
        "/tr", timestamp_url, "/td", "SHA256",
    ]
    if has_cert_file:
        cmd.extend(["/f", str(cert_path)])
        if cert_password:
            cmd.extend(["/p", cert_password])
    elif has_thumbprint:
        cmd.extend(["/sha1", thumbprint.strip(), "/s", cert_store])
        if use_machine_store:
            cmd.append("/sm")
    elif has_subject:
        cmd.extend(["/n", subject.strip(), "/s", cert_store])
        if use_machine_store:
            cmd.append("/sm")

    cmd.append(str(executable_path))
    try:
        res = subprocess.run(
            cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=120,
        )
    except subprocess.TimeoutExpired:
        return {"signed": False, "status": "SIGN_FAILED", "error": "signtool timed out"}
    if res.returncode == 0:
        verify_cmd = [str(tool), "verify", "/pa", "/v", str(executable_path)]
        try:
            res_v = subprocess.run(
                verify_cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=30,
            )
            verified = (res_v.returncode == 0)
        except Exception:
            verified = False

        if not verified:
            return {
                "signed": False,
                "status": "SIGN_VERIFY_FAILED",
                "error": "signtool signed the executable but Authenticode verification failed",
            }
        return {
            "signed": True,
            "status": "AUTHENTICODE_SIGNED",
            "signtool": str(tool),
            "timestamp_url": timestamp_url,
            "verified": True,
        }
    return {
        "signed": False,
        "status": "SIGN_FAILED",
        "error": res.stderr.strip() or res.stdout.strip()
    }


def resolve_signing_requested(
    *,
    cert_path: Optional[Path] = None,
    thumbprint: Optional[str] = None,
    subject: Optional[str] = None,
) -> bool:
    """Return True when CLI options or environment credentials request Authenticode signing."""
    return bool(
        cert_path
        or (thumbprint or "").strip()
        or (subject or "").strip()
        or (os.environ.get("FLOWPILOT_SIGN_PFX_PATH") or "").strip()
        or (os.environ.get("FLOWPILOT_SIGN_CERT_BASE64") or "").strip()
        or (os.environ.get("FLOWPILOT_SIGN_THUMBPRINT") or "").strip()
        or (os.environ.get("FLOWPILOT_SIGN_SUBJECT") or "").strip()
    )


def sign_target_with_credentials(
    target_path: Path,
    *,
    cert_path: Optional[Path] = None,
    cert_password: Optional[str] = None,
    thumbprint: Optional[str] = None,
    subject: Optional[str] = None,
    cert_store: str = "My",
    use_machine_store: bool = False,
    signtool_path: Optional[Path] = None,
    timestamp_url: str = "http://timestamp.digicert.com",
) -> tuple[bool, dict]:
    """Resolve CLI/env signing credentials, sign target_path, and fail closed if requested signing fails."""
    if cert_password is None and os.environ.get("FLOWPILOT_SIGN_PASSWORD"):
        cert_password = os.environ.get("FLOWPILOT_SIGN_PASSWORD")

    temp_cert_file = None
    env_pfx_raw = (os.environ.get("FLOWPILOT_SIGN_PFX_PATH") or "").strip()
    env_b64_raw = (os.environ.get("FLOWPILOT_SIGN_CERT_BASE64") or "").strip()
    if not cert_path and env_pfx_raw:
        env_pfx = Path(env_pfx_raw)
        if not env_pfx.is_file():
            raise RuntimeError("Configured signing certificate file does not exist")
        cert_path = env_pfx
    elif not cert_path and env_b64_raw:
        import base64
        import tempfile
        try:
            cert_bytes = base64.b64decode(env_b64_raw, validate=True)
            if not cert_bytes:
                raise ValueError("empty certificate")
            temp_cert_file = tempfile.NamedTemporaryFile(suffix=".pfx", delete=False)
            temp_cert_file.write(cert_bytes)
            temp_cert_file.close()
            cert_path = Path(temp_cert_file.name)
        except Exception as exc:
            if temp_cert_file is not None:
                temp_cert_file.close()
                Path(temp_cert_file.name).unlink(missing_ok=True)
            raise RuntimeError("Configured signing certificate could not be decoded") from exc

    resolved_thumbprint = (thumbprint or os.environ.get("FLOWPILOT_SIGN_THUMBPRINT") or "").strip() or None
    resolved_subject = (subject or os.environ.get("FLOWPILOT_SIGN_SUBJECT") or "").strip() or None
    signing_requested = bool(cert_path or resolved_thumbprint or resolved_subject)

    try:
        signing_info = sign_executable(
            target_path,
            cert_path=cert_path,
            cert_password=cert_password,
            thumbprint=resolved_thumbprint,
            subject=resolved_subject,
            cert_store=cert_store,
            use_machine_store=use_machine_store,
            signtool_path=signtool_path,
            timestamp_url=timestamp_url,
        )
        if signing_requested and not signing_info["signed"]:
            raise RuntimeError(f"Requested signing failed: {signing_info['status']}")
        return signing_requested, signing_info
    finally:
        if temp_cert_file and os.path.exists(temp_cert_file.name):
            try:
                os.unlink(temp_cert_file.name)
            except Exception:
                pass


def main(argv=None) -> dict:
    """Package an unsigned pilot or fail closed when signing was requested."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--cert", type=Path, default=None, help="Path to Authenticode .pfx certificate")
    parser.add_argument("--cert-password-env", metavar="NAME", help="Environment variable holding the .pfx password")
    parser.add_argument("--thumbprint", type=str, default=None, help="SHA-1 thumbprint of certificate in Windows Certificate Store or HSM")
    parser.add_argument("--subject", type=str, default=None, help="Subject name substring of certificate in Windows Certificate Store")
    parser.add_argument("--cert-store", type=str, default="My", help="Certificate store name (default 'My')")
    parser.add_argument("--use-machine-store", action="store_true", help="Use Local Machine certificate store instead of Current User")
    parser.add_argument("--signtool", type=Path, default=None, help="Explicit path to signtool.exe")
    parser.add_argument("--timestamp-url", type=str, default="http://timestamp.digicert.com", help="RFC 3161 timestamp server URL")
    args = parser.parse_args(argv)

    if args.cert_password_env and not args.cert:
        parser.error("--cert-password-env requires --cert")

    cert_password = None
    if args.cert_password_env:
        cert_password = os.environ.get(args.cert_password_env)
        if cert_password is None:
            parser.error(f"Signing password environment variable {args.cert_password_env} is not set")

    # Guard against pre-existing archive before signing mutates FlowPilot.exe in place.
    resolved_archive = args.archive.resolve()
    if resolved_archive.exists():
        raise FileExistsError(f"Refusing to replace existing archive: {resolved_archive}")

    _, signing_info = sign_target_with_credentials(
        args.bundle / "FlowPilot.exe",
        cert_path=args.cert,
        cert_password=cert_password,
        thumbprint=args.thumbprint,
        subject=args.subject,
        cert_store=args.cert_store,
        use_machine_store=args.use_machine_store,
        signtool_path=args.signtool,
        timestamp_url=args.timestamp_url,
    )
    result = package(args.bundle, args.archive)
    result["code_signing"] = signing_info
    return result


if __name__ == "__main__":
    result = main()
    print(json.dumps(result, indent=2))
