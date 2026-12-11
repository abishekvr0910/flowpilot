"""Check that this machine can Authenticode-sign a FlowPilot release.

Reads the same FLOWPILOT_SIGN_* environment variables as the packaging scripts and
reports what is missing. It signs nothing and opens no network connection.

    python -X utf8 scripts/signing_preflight.py
Exit code 0 means READY.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.package_windows_release import find_signtool  # noqa: E402

CERT_QUERY = (
    "Get-ChildItem Cert:\\CurrentUser\\My, Cert:\\LocalMachine\\My -CodeSigningCert "
    "-ErrorAction SilentlyContinue | ForEach-Object { "
    "'{0}|{1}|{2:yyyy-MM-dd}|{3}' -f $_.Thumbprint, $_.Subject, $_.NotAfter, $_.HasPrivateKey }"
)


def code_signing_certificates() -> List[Tuple[str, str, str, bool]]:
    """(thumbprint, subject, not_after, has_private_key) for every code-signing cert."""
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", CERT_QUERY],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    certs = []
    for line in result.stdout.splitlines():
        parts = line.strip().split("|")
        if len(parts) == 4:
            certs.append((parts[0].upper(), parts[1], parts[2], parts[3].strip().lower() == "true"))
    return certs


def check() -> List[str]:
    """Return blocking problems; an empty list means ready."""
    problems: List[str] = []
    signtool = find_signtool()
    print(f"signtool.exe      : {signtool or 'NOT FOUND'}")
    if signtool is None:
        problems.append("Install the Windows SDK signing tools: winget install --id Microsoft.WindowsSDK.10.0.26100")

    thumbprint = (os.environ.get("FLOWPILOT_SIGN_THUMBPRINT") or "").replace(" ", "").upper()
    subject = (os.environ.get("FLOWPILOT_SIGN_SUBJECT") or "").strip()
    pfx = (os.environ.get("FLOWPILOT_SIGN_PFX_PATH") or "").strip()
    selector = "thumbprint" if thumbprint else "subject" if subject else "pfx" if pfx else ""
    print(f"certificate chosen: {selector or 'NONE (set FLOWPILOT_SIGN_THUMBPRINT)'}")
    if not selector:
        problems.append("Set FLOWPILOT_SIGN_THUMBPRINT to your code-signing certificate's thumbprint.")
        certs = code_signing_certificates()
        for tp, subj, until, key in certs:
            print(f"  available: {tp}  {subj}  valid to {until}  private key: {key}")
        if not certs:
            problems.append("No code-signing certificate is installed in the Windows certificate store.")
        return problems

    if selector == "pfx":
        if not Path(pfx).is_file():
            problems.append(f"FLOWPILOT_SIGN_PFX_PATH does not exist: {pfx}")
        return problems

    certs = code_signing_certificates()
    match = [c for c in certs if (thumbprint and c[0] == thumbprint) or (subject and subject.lower() in c[1].lower())]
    if not match:
        problems.append("The chosen certificate is not in the Windows certificate store (is the token plugged in?).")
    elif not any(c[3] for c in match):
        problems.append("The certificate is present but its private key is not reachable (token driver/PIN).")
    for tp, subj, until, key in match:
        print(f"  matched: {tp}  {subj}  valid to {until}  private key: {key}")
    return problems


def main() -> int:
    problems = check()
    if problems:
        print("\nNOT READY")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("\nREADY: both executables can be signed and timestamped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
