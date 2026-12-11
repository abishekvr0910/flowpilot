# Feature: Multilingual Model Provisioning & Integrity Tests
"""
Unit tests for engine/model_downloader.py:
Validates model specs, checksum computation, download worker lifecycle,
atomic temp-to-final replacement, and integrity verification.
"""

import os
import sys
import threading
import tempfile
import unittest
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.model_downloader import (
    MODEL_REGISTRY,
    ModelFileSpec,
    get_model_specs,
    get_total_model_bytes,
    compute_file_sha256,
    get_target_model_dir,
    verify_model_integrity,
    download_model,
    ModelDownloadWorker,
)


class TestModelDownloader(unittest.TestCase):
    def test_model_specs_registry(self):
        small_specs = get_model_specs("small")
        self.assertEqual(len(small_specs), 4)
        names = {s.name for s in small_specs}
        self.assertEqual(names, {"config.json", "model.bin", "tokenizer.json", "vocabulary.txt"})

        base_specs = get_model_specs("base")
        self.assertEqual(len(base_specs), 4)

        indic_specs = get_model_specs("indicconformer-ta")
        self.assertEqual(len(indic_specs), 2)
        names = {s.name for s in indic_specs}
        self.assertEqual(names, {"model.int8.onnx", "vocab.txt"})

        with self.assertRaises(ValueError):
            get_model_specs("nonexistent_model")

        total_bytes = get_total_model_bytes("small")
        self.assertGreater(total_bytes, 400 * 1024 * 1024)

    def test_verify_real_local_small_model(self):
        real_small = Path(__file__).resolve().parent.parent / "models" / "faster-whisper-small"
        if (real_small / "model.bin").is_file():
            is_valid, msg, per_file = verify_model_integrity(real_small, size="small", check_hashes=True)
            self.assertTrue(is_valid, f"Verification failed: {msg}")
            self.assertTrue(all(per_file.values()))

    def test_verify_real_local_indicconformer_model(self):
        real_indic = Path(__file__).resolve().parent.parent / "models" / "indicconformer-ta"
        if (real_indic / "model.int8.onnx").is_file():
            is_valid, msg, per_file = verify_model_integrity(real_indic, size="indicconformer-ta", check_hashes=True)
            self.assertTrue(is_valid, f"Verification failed: {msg}")
            self.assertTrue(all(per_file.values()))

    def test_verify_missing_and_corrupted_model(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            p = Path(tmp_dir)
            is_valid, msg, per_file = verify_model_integrity(p, size="small", check_hashes=False)
            self.assertFalse(is_valid)
            self.assertIn("Missing", msg)

            # Create dummy files with wrong sizes
            (p / "config.json").write_bytes(b"{}")
            (p / "model.bin").write_bytes(b"wrong_size")
            (p / "tokenizer.json").write_bytes(b"{}")
            (p / "vocabulary.txt").write_bytes(b"word")

            is_valid, msg, per_file = verify_model_integrity(p, size="small", check_hashes=False)
            self.assertFalse(is_valid)
            self.assertIn("size mismatch", msg)

    def test_target_model_dir_resolution(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.dict(os.environ, {"FLOWPILOT_MODEL_DIR": tmp_dir}):
                target = get_target_model_dir("small")
                self.assertEqual(target, Path(tmp_dir) / "faster-whisper-small")

    def test_frozen_app_downloads_to_user_profile(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            user_models = Path(tmp_dir) / ".flowpilot" / "models"
            with patch.dict(os.environ, {"FLOWPILOT_MODEL_DIR": ""}), \
                 patch.object(sys, "frozen", True, create=True), \
                 patch("engine.model_downloader.os.path.expanduser", return_value=str(user_models)):
                self.assertEqual(get_target_model_dir("small"), user_models / "faster-whisper-small")

    def test_failed_atomic_replace_preserves_existing_model_file(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            dest = Path(tmp_dir)
            prior = dest / "config.json"
            prior.write_bytes(b"wrong!!")
            payload = b"correct"
            spec = ModelFileSpec("config.json", "https://example.invalid/config.json", len(payload), hashlib.sha256(payload).hexdigest())
            response = MagicMock()
            response.headers = {"content-length": str(len(payload))}
            response.read.side_effect = [payload, b""]
            response.__enter__.return_value = response
            with patch("engine.model_downloader.get_model_specs", return_value=[spec]), \
                 patch("urllib.request.urlopen", return_value=response), \
                 patch.object(Path, "replace", side_effect=OSError("file locked")):
                success, message, _ = download_model(size="small", target_dir=dest)
            self.assertFalse(success)
            self.assertIn("file locked", message)
            self.assertEqual(prior.read_bytes(), b"wrong!!")
            self.assertEqual(list(dest.glob("*.tmp")), [])

    def test_mock_download_success(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            dest = Path(tmp_dir)
            specs = get_model_specs("small")

            dummy_specs = [
                ModelFileSpec(
                    name=s.name, url=s.url, size=100,
                    sha256=hashlib.sha256(b"x" * 100).hexdigest()
                )
                for s in specs
            ]

            def fake_urlopen(req, timeout=60):
                url = req.full_url
                matching = next(s for s in dummy_specs if s.url == url)
                content = b"x" * matching.size
                mock_resp = MagicMock()
                mock_resp.headers = {"content-length": str(matching.size)}
                half = matching.size // 2
                mock_resp.read.side_effect = [content[:half], content[half:], b""]
                mock_resp.__enter__.return_value = mock_resp
                return mock_resp

            with patch("engine.model_downloader.get_model_specs", return_value=dummy_specs), \
                 patch("urllib.request.urlopen", side_effect=fake_urlopen):
                success, msg, out_dir = download_model(size="small", target_dir=dest)
                self.assertTrue(success, f"Download failed: {msg}")
                for s in dummy_specs:
                    self.assertTrue((dest / s.name).is_file())
                    self.assertFalse((dest / f"{s.name}.tmp").exists())

    def test_mock_download_cancelled(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            dest = Path(tmp_dir)
            cancel_called = False

            def cancel_checker():
                nonlocal cancel_called
                cancel_called = True
                return True

            success, msg, out_dir = download_model(size="small", target_dir=dest, cancel_check=cancel_checker)
            self.assertFalse(success)
            self.assertIn("cancelled", msg.lower())

    def test_qt_download_worker_is_independent_of_closing_dialog(self):
        if ModelDownloadWorker is None:
            self.skipTest("PySide6 is not installed")
        from PySide6.QtCore import QCoreApplication, QObject
        app = QCoreApplication.instance() or QCoreApplication([])
        dialog = QObject()
        worker = ModelDownloadWorker(size="small", parent=dialog)
        self.assertIsNone(worker.parent())
        events = []
        worker.download_finished.connect(lambda success, message, dest: events.append((success, message, dest)))
        with patch("engine.model_downloader.download_model", return_value=(False, "cancelled", Path("unused"))):
            worker.start()
            self.assertTrue(worker.wait(2000))
            app.processEvents()
        self.assertEqual(events, [(False, "cancelled", "unused")])
        del dialog

    def test_qt_download_worker_reports_setup_error(self):
        if ModelDownloadWorker is None:
            self.skipTest("PySide6 is not installed")
        from PySide6.QtCore import QCoreApplication
        app = QCoreApplication.instance() or QCoreApplication([])
        worker = ModelDownloadWorker(size="small")
        events = []
        worker.download_finished.connect(lambda success, message, dest: events.append((success, message)))
        with patch("engine.model_downloader.download_model", side_effect=OSError("disk full")):
            worker.start()
            self.assertTrue(worker.wait(2000))
            app.processEvents()
        self.assertEqual(events, [(False, "Model download failed: disk full")])


    def test_live_registered_model_urls_reachable(self):
        """Pre-release network gate: verifies that all URLs in MODEL_REGISTRY are reachable via HTTP and match expected sizes."""
        import urllib.request
        from engine.model_downloader import MODEL_REGISTRY
        for model_name, specs in MODEL_REGISTRY.items():
            for spec in specs:
                req = urllib.request.Request(
                    spec.url,
                    headers={"User-Agent": "FlowPilot-Downloader/3.1.2"}
                )
                try:
                    with urllib.request.urlopen(req, timeout=10) as resp:
                        self.assertEqual(resp.status, 200, f"URL for {spec.name} returned {resp.status}: {spec.url}")
                        cl = resp.headers.get("Content-Length")
                        if cl:
                            self.assertEqual(int(cl), spec.size, f"Size mismatch for {spec.name} at {spec.url}")
                except Exception as e:
                    self.fail(f"Failed to access registered model URL for {model_name}/{spec.name}: {spec.url} ({e})")


class TestResumableDownloadHttpServer(unittest.TestCase):
    """Scripted local HTTP server suite verifying resumable downloads and failure paths."""

    def setUp(self):
        self.requests_seen = []
        self._handler_fn = None
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                parent.requests_seen.append({
                    "path": self.path,
                    "range": self.headers.get("Range"),
                })
                if parent._handler_fn is not None:
                    parent._handler_fn(self)

            def log_message(self, format, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def _spec_for(self, payload: bytes, name: str = "model.bin", path: str = "/model.bin", size_override: int | None = None):
        return ModelFileSpec(
            name=name,
            url=f"http://127.0.0.1:{self.port}{path}",
            size=len(payload) if size_override is None else size_override,
            sha256=hashlib.sha256(payload).hexdigest(),
        )

    def test_resume_from_partial_file_via_http_206(self):
        payload = (b"FlowPilotRangeTest-" * 6000)[:96000]
        half = len(payload) // 2
        spec = self._spec_for(payload)

        def handle(req):
            rng = req.headers.get("Range")
            if rng == f"bytes={half}-":
                body = payload[half:]
                req.send_response(206)
                req.send_header("Content-Range", f"bytes {half}-{len(payload) - 1}/{len(payload)}")
                req.send_header("Content-Length", str(len(body)))
                req.end_headers()
                req.wfile.write(body)
            else:
                req.send_response(400)
                req.end_headers()

        self._handler_fn = handle
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / ".model.bin.part").write_bytes(payload[:half])
            with patch("engine.model_downloader.get_model_specs", return_value=[spec]):
                ok, msg, _ = download_model("small", target_dir=dest, _allow_insecure_loopback=True)
            self.assertTrue(ok, msg)
            self.assertEqual((dest / "model.bin").read_bytes(), payload)
            self.assertFalse((dest / ".model.bin.part").exists())
            self.assertEqual(self.requests_seen[0]["range"], f"bytes={half}-")

    def test_wrong_content_range_restarts_cleanly_from_zero(self):
        payload = b"ABCD" * 512
        spec = self._spec_for(payload)
        calls = {"n": 0}

        def handle(req):
            calls["n"] += 1
            if calls["n"] == 1:
                body = payload[10:]
                req.send_response(206)
                req.send_header("Content-Range", f"bytes 0-{len(body) - 1}/{len(payload)}")
                req.send_header("Content-Length", str(len(body)))
                req.end_headers()
                req.wfile.write(body)
            else:
                req.send_response(200)
                req.send_header("Content-Length", str(len(payload)))
                req.end_headers()
                req.wfile.write(payload)

        self._handler_fn = handle
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / ".model.bin.part").write_bytes(payload[:100])
            with patch("engine.model_downloader.get_model_specs", return_value=[spec]):
                ok, msg, _ = download_model("small", target_dir=dest, _allow_insecure_loopback=True)
            self.assertTrue(ok, msg)
            self.assertEqual(calls["n"], 2)
            self.assertEqual((dest / "model.bin").read_bytes(), payload)

    def test_ignored_range_http_200_overwrites_without_doubling(self):
        payload = b"WXYZ" * 400
        spec = self._spec_for(payload)

        def handle(req):
            req.send_response(200)
            req.send_header("Content-Length", str(len(payload)))
            req.end_headers()
            req.wfile.write(payload)

        self._handler_fn = handle
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / ".model.bin.part").write_bytes(payload[:300])
            with patch("engine.model_downloader.get_model_specs", return_value=[spec]):
                ok, msg, _ = download_model("small", target_dir=dest, _allow_insecure_loopback=True)
            self.assertTrue(ok, msg)
            self.assertEqual((dest / "model.bin").read_bytes(), payload)

    def test_http_416_clears_part_and_restarts(self):
        payload = b"416-Restart-" * 200
        spec = self._spec_for(payload)
        calls = {"n": 0}

        def handle(req):
            calls["n"] += 1
            if req.headers.get("Range"):
                req.send_response(416)
                req.end_headers()
            else:
                req.send_response(200)
                req.send_header("Content-Length", str(len(payload)))
                req.end_headers()
                req.wfile.write(payload)

        self._handler_fn = handle
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            (dest / ".model.bin.part").write_bytes(payload[:128])
            with patch("engine.model_downloader.get_model_specs", return_value=[spec]):
                ok, msg, _ = download_model("small", target_dir=dest, _allow_insecure_loopback=True)
            self.assertTrue(ok, msg)
            self.assertEqual(calls["n"], 2)
            self.assertEqual((dest / "model.bin").read_bytes(), payload)

    def test_corrupt_sha256_deletes_part_and_fails(self):
        expected = b"good-bytes" * 100
        corrupt = b"bad!-bytes" * 100
        spec = self._spec_for(expected)

        def handle(req):
            req.send_response(200)
            req.send_header("Content-Length", str(len(corrupt)))
            req.end_headers()
            req.wfile.write(corrupt)

        self._handler_fn = handle
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with patch("engine.model_downloader.get_model_specs", return_value=[spec]):
                ok, msg, _ = download_model("small", target_dir=dest, _allow_insecure_loopback=True)
            self.assertFalse(ok)
            self.assertIn("Checksum verification failed", msg)
            self.assertFalse((dest / ".model.bin.part").exists())
            self.assertFalse((dest / "model.bin").exists())

    def test_oversized_header_and_stream_rejected(self):
        payload = b"tiny" * 50
        spec = self._spec_for(payload)

        # Case 1: Content-Length > spec.size
        def handle_header(req):
            req.send_response(200)
            req.send_header("Content-Length", str(len(payload) + 128))
            req.end_headers()
            req.wfile.write(payload + b"x" * 128)

        self._handler_fn = handle_header
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with patch("engine.model_downloader.get_model_specs", return_value=[spec]):
                ok, msg, _ = download_model("small", target_dir=dest, _allow_insecure_loopback=True)
            self.assertFalse(ok)
            self.assertIn("Oversized", msg)
            self.assertFalse((dest / ".model.bin.part").exists())

        # Case 2: No Content-Length, stream sends extra bytes beyond spec.size
        def handle_stream(req):
            req.send_response(200)
            req.end_headers()
            req.wfile.write(payload + b"extra-payload-bytes")

        self._handler_fn = handle_stream
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with patch("engine.model_downloader.get_model_specs", return_value=[spec]):
                ok, msg, _ = download_model("small", target_dir=dest, _allow_insecure_loopback=True)
            self.assertFalse(ok)
            self.assertIn("Oversized", msg)
            self.assertFalse((dest / ".model.bin.part").exists())

    def test_cancel_preserves_part_and_second_call_resumes(self):
        payload = os.urandom(140000)
        spec = self._spec_for(payload)
        first_chunk = 65536

        def handle(req):
            rng = req.headers.get("Range")
            if rng and rng.startswith("bytes="):
                start = int(rng[len("bytes="):].rstrip("-"))
                body = payload[start:]
                req.send_response(206)
                req.send_header("Content-Range", f"bytes {start}-{len(payload) - 1}/{len(payload)}")
                req.send_header("Content-Length", str(len(body)))
                req.end_headers()
                req.wfile.write(body)
            else:
                req.send_response(200)
                req.send_header("Content-Length", str(len(payload)))
                req.end_headers()
                req.wfile.write(payload[:first_chunk])
                req.wfile.flush()
                req.wfile.write(payload[first_chunk:])

        self._handler_fn = handle
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            progress_calls = {"n": 0}

            def cancel_after_chunk():
                return progress_calls["n"] >= 1

            def on_prog(pct, done, total, fname):
                progress_calls["n"] += 1

            with patch("engine.model_downloader.get_model_specs", return_value=[spec]):
                ok1, msg1, _ = download_model(
                    "small",
                    target_dir=dest,
                    progress_callback=on_prog,
                    cancel_check=cancel_after_chunk,
                    _allow_insecure_loopback=True,
                )
            self.assertFalse(ok1)
            self.assertIn("cancelled", msg1.lower())
            part_path = dest / ".model.bin.part"
            self.assertTrue(part_path.is_file())
            saved_len = part_path.stat().st_size
            self.assertGreater(saved_len, 0)
            self.assertLess(saved_len, len(payload))

            with patch("engine.model_downloader.get_model_specs", return_value=[spec]):
                ok2, msg2, _ = download_model("small", target_dir=dest, _allow_insecure_loopback=True)
            self.assertTrue(ok2, msg2)
            self.assertEqual((dest / "model.bin").read_bytes(), payload)
            self.assertFalse(part_path.exists())
            self.assertEqual(self.requests_seen[-1]["range"], f"bytes={saved_len}-")

    def test_dropped_stream_retries_and_resumes(self):
        payload = os.urandom(90000)
        split = 70000
        spec = self._spec_for(payload)
        calls = {"n": 0}

        def handle(req):
            calls["n"] += 1
            if calls["n"] == 1:
                req.send_response(200)
                req.send_header("Content-Length", str(len(payload)))
                req.end_headers()
                req.wfile.write(payload[:split])
                req.wfile.flush()
                # Prematurely stop writing and close connection
                return
            rng = req.headers.get("Range")
            self.assertIsNotNone(rng)
            start = int(rng[len("bytes="):].rstrip("-"))
            body = payload[start:]
            req.send_response(206)
            req.send_header("Content-Range", f"bytes {start}-{len(payload) - 1}/{len(payload)}")
            req.send_header("Content-Length", str(len(body)))
            req.end_headers()
            req.wfile.write(body)

        self._handler_fn = handle
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with patch("engine.model_downloader.get_model_specs", return_value=[spec]):
                ok, msg, _ = download_model("small", target_dir=dest, max_retries=3, _allow_insecure_loopback=True)
            self.assertTrue(ok, msg)
            self.assertEqual(calls["n"], 2)
            self.assertEqual((dest / "model.bin").read_bytes(), payload)

    def test_non_loopback_http_rejected(self):
        spec = ModelFileSpec(
            name="model.bin",
            url="http://example.invalid/model.bin",
            size=10,
            sha256=hashlib.sha256(b"0123456789").hexdigest(),
        )
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            with patch("engine.model_downloader.get_model_specs", return_value=[spec]):
                ok, msg, _ = download_model("small", target_dir=dest, _allow_insecure_loopback=True)
            self.assertFalse(ok)
            self.assertIn("Insecure model URL scheme", msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
