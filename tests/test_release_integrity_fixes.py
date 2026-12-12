"""Focused regressions for configuration, injection, formatting, and release gates."""

import hashlib
import json
import io
import os
import ctypes
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from engine.config import load_config, save_config
from engine.text_injector import TextInjector
from engine.writing_intelligence import WritingIntelligence
from tests import run_all_tests
from ui.notetaker_view import _parse_decision_lines
from scripts.collect_license_notices import toc_sources
from scripts.package_windows_release import REQUIRED_NOTICES, main as package_main, sign_executable


def test_injector_process_detection_is_live():
    with patch("engine.text_injector.HAS_WIN32", True), \
         patch("engine.text_injector.sys.platform", "win32"), \
         patch("engine.text_injector.win32process.GetWindowThreadProcessId", return_value=(7, os.getpid())), \
         patch("engine.text_injector.psutil.Process") as process:
        process.return_value.name.return_value = "Slack.exe"
        assert TextInjector._is_flowpilot_window(12345) is True
        assert TextInjector._get_target_process_name(12345) == "slack.exe"


def test_failed_config_write_keeps_last_good_file():
    with tempfile.TemporaryDirectory(prefix="flowpilot-config-atomic-") as folder:
        cfg_file = Path(folder) / "config.json"
        with patch.dict(os.environ, {"FLOWPILOT_CONFIG_FILE": str(cfg_file)}):
            assert save_config({"hotkey": "F9"}) is True
            with patch("engine.config.json.dump", side_effect=RuntimeError("interrupted serialization")):
                assert save_config({"hotkey": "F10"}) is False
        assert json.loads(cfg_file.read_text(encoding="utf-8")) == {"hotkey": "F9"}
        assert not list(Path(folder).glob(".config.json.*.tmp"))


def test_spoken_tab_requires_explicit_command():
    writer = WritingIntelligence(config={"language": "en"}, personalization=object())
    prose, changes = writer._apply_spoken_commands("The browser tab crashed.")
    assert prose == "The browser tab crashed."
    assert "Inserted tab" not in changes
    command, changes = writer._apply_spoken_commands("name press tab value")
    assert "\t" in command
    assert "Inserted tab" in changes


def test_decision_export_drops_markup_prefix():
    assert _parse_decision_lines("- **Decision:** Ship on Friday\n- Other note") == ["Ship on Friday"]


def test_strict_release_gate_rejects_skips():
    skipped = subprocess.CompletedProcess(
        args=["python", "fake.py"], returncode=0,
        stdout="[RESULT] SKIPPED: no interactive desktop", stderr=""
    )
    with patch.object(run_all_tests, "TESTS", [("synthetic skip", "fake.py")]), \
         patch.object(run_all_tests.subprocess, "run", return_value=skipped):
        with redirect_stdout(io.StringIO()) as output:
            assert run_all_tests.run_suite(require_all=True) is False
            assert run_all_tests.run_suite(require_all=False) is True
        assert "RELEASE GATE BLOCKED" in output.getvalue()


def test_fresh_profile_keeps_history_disabled():
    with tempfile.TemporaryDirectory(prefix="flowpilot-fresh-profile-") as folder:
        config_file = Path(folder) / "config.json"
        with patch.dict(os.environ, {
            "FLOWPILOT_CONFIG_DIR": folder,
            "FLOWPILOT_CONFIG_FILE": str(config_file),
        }):
            assert load_config()["save_history_text"] is False
        assert json.loads(config_file.read_text(encoding="utf-8"))["save_history_text"] is False
        assert not (Path(folder) / "history" / "history_vault.json").exists()


def test_existing_profile_survives_packaged_launch():
    """Launch the actual candidate with an isolated, previously populated profile."""
    with tempfile.TemporaryDirectory(prefix="flowpilot-existing-profile-") as folder:
        root = Path(folder)
        (root / "history").mkdir()
        expected = {
            "config.json": {
                "hotkey": "<f9>",
                "language": "hi",
                "save_history_text": True,
                "local_model_size": "base",
            },
            "personalization.json": {
                "version": 2,
                "dictionary": [{
                    "term": "ReleaseProbe", "alias": "release probe",
                    "aliases": ["release probe"], "language": "en", "profile": "developer",
                }],
                "snippets": [{"trigger": "existing phrase", "expansion": "Existing pilot output"}],
                "tombstones": ["term:deleted probe"],
            },
            "companion.json": {
                "schema_version": 1,
                "selected_asset_id": "kitty",
                "appearance_locked": True,
                "cat_palette": "orange tabby",
                "hud_x": 120,
                "hud_y": 160,
            },
            "history/history_vault.json": {
                "entries": [{
                    "id": "existing-record", "formatted_text": "Existing pilot note",
                    "raw_text": "Existing pilot note", "language": "en",
                }],
            },
        }
        for relative_path, content in expected.items():
            (root / relative_path).write_text(
                json.dumps(content, ensure_ascii=False), encoding="utf-8"
            )

        test_env = os.environ.copy()
        test_env["FLOWPILOT_CONFIG_DIR"] = folder
        test_env["FLOWPILOT_CONFIG_FILE"] = str(root / "config.json")
        test_env["FLOWPILOT_SMOKE_USE_CALLER_PROFILE"] = "1"
        test_env["FLOWPILOT_TEST_EXE"] = os.path.abspath(
            test_env.get("FLOWPILOT_TEST_EXE")
            or str(PROJECT_ROOT / "dist" / "FlowPilot" / "FlowPilot.exe")
        )
        newest_source_mtime = max(
            p.stat().st_mtime
            for folder in ("engine", "ui")
            for p in PROJECT_ROOT.rglob(folder + "/*.py")
        )
        if Path(test_env["FLOWPILOT_TEST_EXE"]).stat().st_mtime < newest_source_mtime:
            print(
                "[RELEASE] WARNING: the packaged binary is older than the newest source file.\n"
                f"[RELEASE]   binary : {test_env['FLOWPILOT_TEST_EXE']}\n"
                "[RELEASE]   Rebuild the binary or stage FLOWPILOT_TEST_EXE before trusting this result."
            )
        smoke = subprocess.run(
            [sys.executable, "-X", "utf8", str(PROJECT_ROOT / "tests" / "test_standalone_binary_smoke.py")],
            cwd=PROJECT_ROOT, env=test_env, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=90,
        )
        assert smoke.returncode == 0, (smoke.stdout[-2000:], smoke.stderr[-2000:])
        assert "STANDALONE BINARY SMOKE TEST PASSED" in smoke.stdout
        for relative_path, content in expected.items():
            actual = json.loads((root / relative_path).read_text(encoding="utf-8"))
            for key, value in content.items():
                if relative_path == "companion.json" and key == "schema_version":
                    assert actual.get(key) == 2, (relative_path, key)
                    assert actual.get("visibility_mode") == "smart"
                    assert actual.get("last_visible_mode") == "smart"
                    continue
                assert actual.get(key) == value, (relative_path, key)


def test_requested_signing_failure_never_creates_archive():
    with tempfile.TemporaryDirectory(prefix="flowpilot-signing-check-") as folder:
        bundle = Path(folder) / "bundle"
        bundle.mkdir()
        cert = Path(folder) / "signing.pfx"
        cert.write_bytes(b"test certificate placeholder")
        archive = Path(folder) / "candidate.zip"
        with patch("scripts.package_windows_release.sign_executable", return_value={
            "signed": False, "status": "SIGN_FAILED",
        }), patch("scripts.package_windows_release.package") as package:
            try:
                package_main(["--bundle", str(bundle), "--archive", str(archive), "--cert", str(cert)])
            except RuntimeError as exc:
                assert "SIGN_FAILED" in str(exc)
            else:
                raise AssertionError("Requested signing did not fail closed")
            package.assert_not_called()
        assert not archive.exists()


def test_failed_authenticode_verification_is_not_reported_as_signed():
    with tempfile.TemporaryDirectory(prefix="flowpilot-sign-verify-") as folder:
        tool = Path(folder) / "signtool.exe"
        tool.write_bytes(b"stub")
        executable = Path(folder) / "FlowPilot.exe"
        executable.write_bytes(b"stub")
        sign_result = subprocess.CompletedProcess([], 0, "signed", "")
        verify_result = subprocess.CompletedProcess([], 1, "", "bad signature")
        with patch("scripts.package_windows_release.subprocess.run", side_effect=[sign_result, verify_result]):
            result = sign_executable(executable, thumbprint="A" * 40, signtool_path=tool)
        assert result["signed"] is False
        assert result["status"] == "SIGN_VERIFY_FAILED"


def test_invalid_ci_signing_secret_does_not_publish_unsigned_archive():
    with tempfile.TemporaryDirectory(prefix="flowpilot-invalid-cert-") as folder:
        bundle = Path(folder) / "bundle"
        bundle.mkdir()
        archive = Path(folder) / "candidate.zip"
        with patch.dict(os.environ, {"FLOWPILOT_SIGN_CERT_BASE64": "not base64!!!", "FLOWPILOT_SIGN_PFX_PATH": ""}), \
             patch("scripts.package_windows_release.package") as package:
            try:
                package_main(["--bundle", str(bundle), "--archive", str(archive)])
            except RuntimeError as exc:
                assert "certificate could not be decoded" in str(exc)
            else:
                raise AssertionError("Invalid CI certificate silently fell back to unsigned")
            package.assert_not_called()
        assert not archive.exists()


def test_unicode_sendinput_uses_native_pointer_layout_and_surrogate_pair():
    sent = {}

    def capture(count, events, size):
        sent["size"] = size
        sent["scan_codes"] = [events[i].ki.wScan for i in range(count)]
        return count

    user32 = MagicMock()
    user32.SendInput.side_effect = capture
    with patch("engine.text_injector.HAS_WIN32", True), \
         patch("engine.text_injector.sys.platform", "win32"), \
         patch("engine.text_injector.win32gui.IsWindow", return_value=False), \
         patch.object(TextInjector, "_get_target_process_name", return_value="notepad.exe"), \
         patch.object(TextInjector, "_resolve_verified_foreground", return_value=(True, 123, "")), \
         patch("engine.text_injector.target_has_higher_integrity", return_value=False), \
         patch.object(ctypes.windll, "user32", user32):
        assert TextInjector.inject_unicode_sendinput("A😀", target_hwnd=123)

    assert sent["size"] == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
    assert sent["scan_codes"] == [0x0041, 0x0041, 0xD83D, 0xD83D, 0xDE00, 0xDE00]


def test_unicode_fallback_refuses_terminal_newline_without_dispatch():
    with patch("engine.text_injector.HAS_WIN32", True), \
         patch("engine.text_injector.sys.platform", "win32"), \
         patch.object(TextInjector, "_get_target_process_name", return_value="cmd.exe"), \
         patch.object(ctypes.windll, "user32") as user32:
        assert TextInjector.inject_unicode_sendinput("echo hello\n", target_hwnd=123) is False
        user32.SendInput.assert_not_called()


def test_packager_help_imports_cleanly():
    result = subprocess.run(
        [sys.executable, "-X", "utf8", str(PROJECT_ROOT / "scripts" / "package_windows_release.py"), "--help"],
        cwd=PROJECT_ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=20,
    )
    assert result.returncode == 0, result.stderr
    assert "--cert-password-env" in result.stdout


def test_release_notices_exist_in_a_fresh_checkout():
    for relative_path in REQUIRED_NOTICES:
        assert (PROJECT_ROOT / relative_path).is_file(), relative_path


def test_installer_ships_third_party_notices():
    """The Inno Setup installer must carry the same license notices as the portable ZIP."""
    iss = (PROJECT_ROOT / "installer" / "flowpilot_setup.iss").read_text(encoding="utf-8")
    assert 'Source: "..\\licenses\\*"; DestDir: "{app}\\licenses"' in iss
    assert 'Source: "..\\THIRD_PARTY_LICENSES.md"' in iss
    assert "recursesubdirs" in iss.split('Source: "..\\licenses\\*"', 1)[1].splitlines()[0]


def _iss_section(name: str) -> list:
    iss = (PROJECT_ROOT / "installer" / "flowpilot_setup.iss").read_text(encoding="utf-8")
    body = iss.split(f"[{name}]\n", 1)
    assert len(body) == 2, f"installer has no [{name}] section"
    lines = body[1].split("\n[", 1)[0].splitlines()
    return [line for line in lines if line.strip() and not line.startswith(";")]


def test_upgrade_removes_files_the_new_version_no_longer_ships():
    """An upgrade used to leave about 900 files of older versions in the program folder."""
    assert _iss_section("InstallDelete") == [
        'Type: filesandordirs; Name: "{app}\\_internal"',
        'Type: filesandordirs; Name: "{app}\\licenses"',
    ]
    # Never the whole {app}: the user may have picked a folder that holds other files.
    assert _iss_section("UninstallDelete") == ['Type: filesandordirs; Name: "{app}\\_internal"']


def test_python_notice_manifest_matches_the_notice_files():
    folder = PROJECT_ROOT / "licenses" / "python"
    entries = json.loads((folder / "MANIFEST.json").read_text(encoding="utf-8"))
    listed = {entry["notice_file"] for entry in entries}
    on_disk = {p.relative_to(PROJECT_ROOT).as_posix() for p in folder.rglob("*") if p.is_file() and p.parent != folder}
    assert listed == on_disk
    for entry in entries:
        assert hashlib.sha256((PROJECT_ROOT / entry["notice_file"]).read_bytes()).hexdigest() == entry["sha256"]


def test_bundled_native_libraries_are_documented_with_a_licence_text():
    page = (PROJECT_ROOT / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8")
    for name in ("cudnn64_9.dll", "libiomp5md.dll", "oneMKL", "vcruntime140.dll", "ucrtbase.dll"):
        assert name in page, name
    folders = [p.name for p in (PROJECT_ROOT / "licenses" / "native").iterdir()]
    assert folders
    for name in folders:
        assert f"licenses/native/{name}/" in page, name


def _run_frozen_startup(code: str, **env) -> subprocess.CompletedProcess:
    hook = PROJECT_ROOT / "installer" / "rth_no_ffmpeg.py"
    script = (
        "import builtins, runpy, sys\n"
        "real = builtins.__import__\n"
        "def guarded(name, g=None, l=None, fromlist=(), level=0):\n"
        "    if level == 0 and name.split('.')[0] == 'av' and 'av' not in sys.modules:\n"
        "        raise ModuleNotFoundError(\"No module named 'av'\")\n"
        "    return real(name, g, l, fromlist, level)\n"
        "builtins.__import__ = guarded\n"
        f"runpy.run_path({str(hook)!r})\n" + code
    )
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-c", script], cwd=PROJECT_ROOT, env={**os.environ, **env},
        capture_output=True, encoding="utf-8", errors="replace", timeout=120,
    )


def test_packaged_app_transcribes_without_ffmpeg():
    result = _run_frozen_startup(
        "import io, faster_whisper\n"
        "from faster_whisper.audio import decode_audio\n"
        "try:\n"
        "    decode_audio(io.BytesIO(b'not audio'))\n"
        "except RuntimeError as exc:\n"
        "    print('REFUSED', exc)\n"
    )
    assert result.returncode == 0, result.stderr
    assert "REFUSED" in result.stdout and "WAV" in result.stdout


def test_packaged_app_ignores_a_global_asio_switch():
    """sounddevice would look for the ASIO library, which the package leaves out, and fail to start."""
    result = _run_frozen_startup("import os; print('SD_ENABLE_ASIO' in os.environ)", SD_ENABLE_ASIO="1")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"


def test_packager_refuses_ffmpeg_and_asio_files():
    from scripts.package_windows_release import unwanted_native_files

    names = ["FlowPilot/_internal/av.libs/libx264-165.dll", "FlowPilot/_internal/av/_core.pyd",
             "FlowPilot/_internal/_sounddevice_data/portaudio-binaries/libportaudio64bit-asio.dll",
             "FlowPilot/_internal/_sounddevice_data/portaudio-binaries/libportaudio64bit.dll",
             "FlowPilot/_internal/avatar.png", "licenses/python/av-18.1.0/LICENSE.txt"]
    assert unwanted_native_files(names) == names[:3]


def test_toc_sources_reads_nested_pyinstaller_records():
    toc = ("out.pyz", [("a.b", str(PROJECT_ROOT / "a.py"), "PYMODULE"), ("ns", None, "PYMODULE")], False)
    assert list(toc_sources(toc)) == [(PROJECT_ROOT / "a.py").resolve()]


def _stage_fake_installer_env(folder: Path, *, write_installer_ok: bool = True):
    """Build an isolated dist/bundle/iss tree so package_installer runs without touching repo dist/."""
    dist_dir = folder / "dist"
    bundle_dir = dist_dir / "FlowPilot"
    bundle_dir.mkdir(parents=True)
    (bundle_dir / "FlowPilot.exe").write_bytes(b"stub-exe")
    iss_path = folder / "flowpilot_setup.iss"
    iss_path.write_text("; stub iss", encoding="utf-8")

    def fake_iscc_run(*_args, **_kwargs):
        from engine import __version__
        out_exe = dist_dir / f"FlowPilot-Setup-v{__version__}.exe"
        if write_installer_ok:
            out_exe.write_bytes(b"stub-setup-exe")
            return subprocess.CompletedProcess([], 0, "ok", "")
        return subprocess.CompletedProcess([], 1, "", "iscc failed")

    return dist_dir, bundle_dir, iss_path, fake_iscc_run


def test_existing_archive_rejected_before_signing():
    with tempfile.TemporaryDirectory(prefix="flowpilot-archive-exists-") as folder:
        root = Path(folder)
        bundle = root / "bundle"
        bundle.mkdir()
        (bundle / "FlowPilot.exe").write_bytes(b"exe")
        cert = root / "signing.pfx"
        cert.write_bytes(b"pfx-placeholder")
        archive = root / "existing.zip"
        archive.write_bytes(b"keep-me")

        with patch("scripts.package_windows_release.sign_executable") as sign_mock:
            try:
                package_main(["--bundle", str(bundle), "--archive", str(archive), "--cert", str(cert)])
            except FileExistsError:
                pass
            else:
                raise AssertionError("Expected FileExistsError when archive already exists")
            sign_mock.assert_not_called()
        assert archive.read_bytes() == b"keep-me"


def _clean_signing_env(**overrides: str) -> dict[str, str]:
    env = {
        k: ""
        for k in (
            "FLOWPILOT_SIGN_PFX_PATH",
            "FLOWPILOT_SIGN_CERT_BASE64",
            "FLOWPILOT_SIGN_THUMBPRINT",
            "FLOWPILOT_SIGN_PASSWORD",
            "FLOWPILOT_SIGN_SUBJECT",
        )
    }
    env.update(overrides)
    return env


def _run_installer_with_statuses(
    bundle_status: str,
    installer_status: str,
    *,
    sign_result: dict | None = None,
    **env_overrides: str,
):
    from scripts import package_installer
    from engine import __version__

    with tempfile.TemporaryDirectory(prefix="flowpilot-inst-sig-") as folder:
        root = Path(folder)
        dist_dir, bundle_dir, iss_path, fake_iscc = _stage_fake_installer_env(root)
        setup_exe = dist_dir / f"FlowPilot-Setup-v{__version__}.exe"
        clean_env = _clean_signing_env(**env_overrides)

        def status_for(path):
            return bundle_status if Path(path).name == "FlowPilot.exe" else installer_status

        sign_payload = sign_result or {"signed": True, "status": "AUTHENTICODE_SIGNED"}
        with patch.dict(os.environ, clean_env), \
             patch.object(package_installer, "DIST_DIR", dist_dir), \
             patch.object(package_installer, "BUNDLE_DIR", bundle_dir), \
             patch.object(package_installer, "ISS_PATH", iss_path), \
             patch.object(package_installer, "find_iscc", return_value=Path("ISCC.exe")), \
             patch.object(package_installer.subprocess, "run", side_effect=fake_iscc), \
             patch("scripts.package_windows_release.sign_executable", return_value=sign_payload) as sign_mock, \
             patch("scripts.package_windows_release.get_authenticode_status", side_effect=status_for):
            try:
                rc = package_installer.main()
            except SystemExit as exc:
                rc = exc.code
            return rc, Path(str(setup_exe) + ".sha256").exists(), sign_mock


def test_installer_honors_flowpilot_sign_subject_env():
    rc, sidecar_exists, sign_mock = _run_installer_with_statuses(
        "Valid",
        "Valid",
        FLOWPILOT_SIGN_SUBJECT="FlowPilot Test Signer",
    )
    assert rc == 0
    sign_mock.assert_called_once()
    assert sign_mock.call_args.kwargs.get("subject") == "FlowPilot Test Signer"
    assert sidecar_exists


def test_installer_fails_when_requested_signing_leaves_setup_unsigned():
    rc, sidecar_exists, _ = _run_installer_with_statuses(
        "NotSigned",
        "NotSigned",
        FLOWPILOT_SIGN_SUBJECT="FlowPilot Test Signer",
    )
    assert rc != 0
    assert not sidecar_exists


def test_installer_fails_when_bundled_exe_signed_but_setup_ends_up_unsigned():
    rc, sidecar_exists, _ = _run_installer_with_statuses("Valid", "NotSigned")
    assert rc != 0
    assert not sidecar_exists


def test_installer_allows_unsigned_pilot_when_no_signing_requested_and_bundle_unsigned():
    rc, sidecar_exists, sign_mock = _run_installer_with_statuses("NotSigned", "NotSigned")
    assert rc == 0
    assert sidecar_exists
    sign_mock.assert_not_called()


def test_installer_fails_when_bundled_exe_signature_unknown():
    for unknown_status in ("Unknown", ""):
        rc, sidecar_exists, _ = _run_installer_with_statuses(unknown_status, "NotSigned")
        assert rc != 0
        assert not sidecar_exists


def test_installer_rejects_untrusted_partial_and_unknown_signature_combinations():
    disallowed = (
        ("HashMismatch", "Valid", {}),
        ("NotTrusted", "Valid", {}),
        ("NotSigned", "Unknown", {}),
        ("NotSigned", "", {}),
        ("NotSigned", "HashMismatch", {}),
        ("NotSigned", "NotTrusted", {}),
        ("Unknown", "Valid", {}),
        ("Valid", "HashMismatch", {}),
        ("Valid", "Unknown", {}),
        ("NotSigned", "Valid", {}),
        ("NotSigned", "Valid", {"FLOWPILOT_SIGN_SUBJECT": "FlowPilot Test Signer"}),
    )
    for bundle_status, installer_status, env_overrides in disallowed:
        rc, sidecar_exists, _ = _run_installer_with_statuses(
            bundle_status,
            installer_status,
            **env_overrides,
        )
        assert rc != 0, f"Expected failure for bundle={bundle_status!r}, installer={installer_status!r}, env={env_overrides!r}"
        assert not sidecar_exists, f"Unexpected sidecar for bundle={bundle_status!r}, installer={installer_status!r}"



def test_installer_help_exits_without_compiling():
    """`package_installer.py --help` used to ignore its arguments and run ISCC,
    rebuilding the Setup exe from whatever bundle sat in dist/."""
    import pytest
    from scripts import package_installer

    def refuse():
        raise AssertionError("--help must not reach the Inno Setup compiler")

    with patch.object(package_installer, "find_iscc", side_effect=refuse), \
            redirect_stdout(io.StringIO()) as out:
        with pytest.raises(SystemExit) as exited:
            package_installer.main(["--help"])
    assert exited.value.code == 0
    assert "usage" in out.getvalue().lower()


def test_signing_preflight_reports_missing_tools_and_certificate():
    """The preflight must say NOT READY, with reasons, on an unprepared machine."""
    from scripts import signing_preflight

    clean = {k: v for k, v in os.environ.items() if not k.startswith("FLOWPILOT_SIGN_")}
    with patch.dict(os.environ, clean, clear=True), \
            patch.object(signing_preflight, "find_signtool", return_value=None), \
            patch.object(signing_preflight, "code_signing_certificates", return_value=[]), \
            redirect_stdout(io.StringIO()):
        problems = signing_preflight.check()
        assert signing_preflight.main() == 1
    assert any("Windows SDK" in p for p in problems)
    assert any("FLOWPILOT_SIGN_THUMBPRINT" in p for p in problems)
    assert any("No code-signing certificate" in p for p in problems)

    with patch.dict(os.environ, {**clean, "FLOWPILOT_SIGN_THUMBPRINT": "AB CD"}, clear=True), \
            patch.object(signing_preflight, "find_signtool", return_value=Path("signtool.exe")), \
            patch.object(signing_preflight, "code_signing_certificates",
                         return_value=[("ABCD", "CN=Example", "2027-01-01", True)]), \
            redirect_stdout(io.StringIO()):
        assert signing_preflight.check() == []

if __name__ == "__main__":
    test_injector_process_detection_is_live()
    test_failed_config_write_keeps_last_good_file()
    test_spoken_tab_requires_explicit_command()
    test_decision_export_drops_markup_prefix()
    test_strict_release_gate_rejects_skips()
    test_fresh_profile_keeps_history_disabled()
    test_existing_profile_survives_packaged_launch()
    test_requested_signing_failure_never_creates_archive()
    test_existing_archive_rejected_before_signing()
    test_installer_honors_flowpilot_sign_subject_env()
    test_installer_fails_when_requested_signing_leaves_setup_unsigned()
    test_installer_fails_when_bundled_exe_signed_but_setup_ends_up_unsigned()
    test_installer_allows_unsigned_pilot_when_no_signing_requested_and_bundle_unsigned()
    test_installer_fails_when_bundled_exe_signature_unknown()
    test_installer_rejects_untrusted_partial_and_unknown_signature_combinations()
    test_packager_help_imports_cleanly()
    test_release_notices_exist_in_a_fresh_checkout()
    test_installer_ships_third_party_notices()
    test_upgrade_removes_files_the_new_version_no_longer_ships()
    test_python_notice_manifest_matches_the_notice_files()
    test_bundled_native_libraries_are_documented_with_a_licence_text()
    test_packaged_app_transcribes_without_ffmpeg()
    test_packaged_app_ignores_a_global_asio_switch()
    test_packager_refuses_ffmpeg_and_asio_files()
    test_toc_sources_reads_nested_pyinstaller_records()
    test_installer_help_exits_without_compiling()
    test_signing_preflight_reports_missing_tools_and_certificate()
    print("[RESULT] Release integrity regression guards PASSED.")
