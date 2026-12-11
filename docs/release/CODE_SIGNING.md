# Code signing the Windows release

FlowPilot ships two Windows executables: `FlowPilot.exe` (inside the bundle and the
portable ZIP) and `FlowPilot-Setup-v<version>.exe`. The packaging scripts sign both and
refuse a release that is signed on one but not the other. Unsigned builds are allowed
only as an explicit pilot (`NotSigned` on both).

## What you need

| Item | Notes |
|---|---|
| A code-signing certificate | See the options below. |
| `signtool.exe` | Comes with the Windows SDK or Visual Studio's Windows SDK BuildTools package. The packaging scripts search both. On a machine without either, run `winget install --id Microsoft.WindowsSDK.10.0.26100`. `scripts/signing_preflight.py` prints the path it will use. |
| Internet access while signing | The signature is timestamped (RFC 3161, `http://timestamp.digicert.com` by default) so it stays valid after the certificate expires. |

### Certificate options (checked December 2026; confirm prices with the vendor)

| Option | Who can use it | Indicative cost | How it plugs in |
|---|---|---|---|
| Azure Artifact Signing (formerly Trusted Signing) | Organizations in supported countries; **individual developers only in the US and Canada** | about $9.99/month (Basic) | Needs `signtool` with the Artifact Signing dlib; not yet wired into these scripts |
| OV or individual-validated certificate on a hardware token (Sectigo, Comodo, SSL.com, DigiCert …) | Individuals and businesses worldwide; individual validation needs no company | from about $219/year through resellers, plus a token if not bundled | Works today: the token's certificate appears in the Windows certificate store, and you pass its thumbprint |
| EV certificate | Registered organizations | higher | Works today, the same way as OV |

Since June 2023, the private key for any public code-signing certificate must live on a
hardware token or cloud HSM, so a downloadable `.pfx` is no longer sold. Certificates
issued from March 2026 are valid for at most about 15 months; signed and timestamped
builds stay valid after expiry.

**SmartScreen:** no certificate type removes the "Windows protected your PC" prompt on
day one. Reputation builds as signed downloads accumulate. Microsoft no longer
recommends paying for EV just to skip SmartScreen.

## Sign a release (OV or EV token)

1. Plug in the token and install the vendor's token driver or middleware.
2. Find the certificate thumbprint:
   ```powershell
   Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert | Format-List Subject, Thumbprint, NotAfter
   ```
3. Run the preflight; it must report `READY`:
   ```powershell
   $env:FLOWPILOT_SIGN_THUMBPRINT = "<thumbprint>"
   .\.venv\Scripts\python.exe -X utf8 scripts\signing_preflight.py
   ```
4. Build and package (the token may ask for its PIN once per signature):
   ```powershell
   .\.venv\Scripts\python.exe -m PyInstaller flowpilot.spec --noconfirm
   .\.venv\Scripts\python.exe -X utf8 scripts\package_windows_release.py --bundle dist\FlowPilot --archive dist\FlowPilot-v3.2.3-windows-x64.zip
   .\.venv\Scripts\python.exe -X utf8 scripts\package_installer.py
   ```
5. Verify both signatures:
   ```powershell
   Get-AuthenticodeSignature dist\FlowPilot\FlowPilot.exe, dist\FlowPilot-Setup-v3.2.3.exe | Format-Table Status, SignerCertificate, Path
   ```
   Both must say `Valid`. The packaging scripts already refuse anything else.

Other selectors: `FLOWPILOT_SIGN_SUBJECT` (subject substring) or `FLOWPILOT_SIGN_PFX_PATH`
plus `FLOWPILOT_SIGN_PASSWORD` (only for a test certificate; never commit either).
