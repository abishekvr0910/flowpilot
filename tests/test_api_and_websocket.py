"""Feature 11: Loopback API and WebSocket lifecycle without real microphone input."""

import sys
import os
import logging
import time
import json
import asyncio
import threading
import numpy as np
from pathlib import Path
import urllib.request
import urllib.error
from unittest.mock import patch, MagicMock
import websockets

logger = logging.getLogger("FlowPilot.ApiWebsocketTest")

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

TEST_API_TOKEN = "flowpilot-test-token-0123456789abcdef"
os.environ["FLOWPILOT_API_TOKEN"] = TEST_API_TOKEN
TEST_CONFIG_FILE = PROJECT_ROOT / f".flowpilot-api-test-{os.getpid()}.json"
os.environ["FLOWPILOT_CONFIG_FILE"] = str(TEST_CONFIG_FILE)

import uvicorn
from engine.server import app

test_server = None

def run_test_server():
    global test_server
    config = uvicorn.Config(app, host="127.0.0.1", port=8765, log_level="warning")
    test_server = uvicorn.Server(config)
    test_server.run()

async def client_test():
    print("=" * 60)
    print("AUDIT TEST 5: UI-TO-BACKEND API & WEBSOCKET VERIFICATION")
    print("=" * 60)

    # Give server time to bind
    await asyncio.sleep(1.0)

    # 1. Test GET /api/config
    print("\n[Step 1] Testing GET /api/config...")
    authorized = {"Authorization": f"Bearer {TEST_API_TOKEN}"}
    try:
        urllib.request.urlopen("http://127.0.0.1:8765/api/config")
        raise AssertionError("Unauthenticated config access unexpectedly succeeded")
    except urllib.error.HTTPError as exc:
        assert exc.code == 401
    try:
        urllib.request.urlopen(urllib.request.Request(
            "http://127.0.0.1:8765/api/config",
            headers={"Authorization": f"Bearer {TEST_API_TOKEN}", "Origin": "https://untrusted.example"},
        ))
        raise AssertionError("Cross-origin config access unexpectedly succeeded")
    except urllib.error.HTTPError as exc:
        assert exc.code == 403
    req = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8765/api/config", headers=authorized))
    config_data = json.loads(req.read().decode())
    print(f"  Status: {req.status}")
    print(f"  Active tone mode: {config_data.get('active_tone_mode')}")
    print(f"  Engine mode: {config_data.get('engine_mode')}")
    assert req.status == 200, "GET /api/config failed"
    assert config_data.get("engine_mode") == "local"
    assert not {"cloud_provider", "groq_api_key", "openai_api_key"}.intersection(config_data)

    # 2. Test POST /api/config
    print("\n[Step 2] Testing POST /api/config...")
    payload = json.dumps({"active_tone_mode": "developer", "engine_mode": "local"}).encode()
    post_req = urllib.request.Request("http://127.0.0.1:8765/api/config", data=payload, headers={"Content-Type": "application/json", **authorized})
    post_res = urllib.request.urlopen(post_req)
    post_data = json.loads(post_res.read().decode())
    print(f"  Status: {post_res.status}")
    print(f"  Response: {post_data.get('status')}")
    assert post_res.status == 200, "POST /api/config failed"

    status_res = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8765/api/v1/status", headers=authorized))
    status_data = json.loads(status_res.read().decode())
    assert status_data.get("active_profile") == "developer", status_data
    assert "language" in status_data, status_data
    assert "save_history_text" in status_data, status_data

    concise_req = urllib.request.Request(
        "http://127.0.0.1:8765/api/config",
        data=json.dumps({"active_tone_mode": "concise", "engine_mode": "local"}).encode(),
        headers={"Content-Type": "application/json", **authorized},
    )
    assert urllib.request.urlopen(concise_req).status == 200
    concise_status = json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8765/api/v1/status", headers=authorized)).read().decode())
    assert concise_status.get("active_profile") == "concise", concise_status

    restore_req = urllib.request.Request(
        "http://127.0.0.1:8765/api/config",
        data=json.dumps({"active_tone_mode": "developer", "engine_mode": "local"}).encode(),
        headers={"Content-Type": "application/json", **authorized},
    )
    assert urllib.request.urlopen(restore_req).status == 200

    bad_profile_req = urllib.request.Request(
        "http://127.0.0.1:8765/api/config",
        data=json.dumps({"active_tone_mode": "not_a_real_profile", "engine_mode": "local"}).encode(),
        headers={"Content-Type": "application/json", **authorized},
    )
    try:
        urllib.request.urlopen(bad_profile_req)
        raise AssertionError("Unsupported active_tone_mode was accepted")
    except urllib.error.HTTPError as exc:
        assert exc.code == 422, f"Expected 422 for invalid tone mode, got {exc.code}"

    for unsupported in ({"engine_mode": "cloud"}, {"groq_api_key": "unused-test-key"}):
        rejected = urllib.request.Request(
            "http://127.0.0.1:8765/api/config",
            data=json.dumps(unsupported).encode(),
            headers={"Content-Type": "application/json", **authorized},
        )
        try:
            urllib.request.urlopen(rejected)
            raise AssertionError("Unsupported cloud setting was accepted")
        except urllib.error.HTTPError as exc:
            assert exc.code == 422

    # A failed disk write must not be reported as a saved setting.
    from engine.server import orchestrator
    original_language = orchestrator.config.get("language")
    rejected_update = urllib.request.Request(
        "http://127.0.0.1:8765/api/config",
        data=json.dumps({"language": "de"}).encode(),
        headers={"Content-Type": "application/json", **authorized},
    )
    with patch("engine.orchestrator.save_config", return_value=False):
        try:
            urllib.request.urlopen(rejected_update)
            raise AssertionError("Failed config save was reported as success")
        except urllib.error.HTTPError as exc:
            assert exc.code == 500
    assert orchestrator.config.get("language") == original_language

    # 2b. Test GET /v1/models (OpenAI compatibility)
    print("\n[Step 2b] Testing GET /v1/models...")
    m_req = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8765/v1/models", headers=authorized))
    m_data = json.loads(m_req.read().decode())
    assert m_req.status == 200, "GET /v1/models failed"
    assert m_data.get("object") == "list"
    print(f"  Status: {m_req.status}, Models: {[m['id'] for m in m_data.get('data', [])]}")

    # 2c. Test Static Files Allowlist Security
    print("\n[Step 2c] Testing Static File Allowlist Security...")
    try:
        urllib.request.urlopen("http://127.0.0.1:8765/AGENTS.md")
        raise AssertionError("Unrestricted access to ui/AGENTS.md unexpectedly succeeded")
    except urllib.error.HTTPError as exc:
        assert exc.code == 403, f"Expected 403 Forbidden for .md file, got {exc.code}"

    html_res = urllib.request.urlopen("http://127.0.0.1:8765/index.html")
    assert html_res.status == 200, "GET /index.html failed"
    print("  Static file allowlist: .md blocked (403), .html served (200).")

    # 2d. Test /v1/audio/transcriptions Upload Size Limits
    print("\n[Step 2d] Testing /v1/audio/transcriptions Upload Limits...")
    boundary = "---------------------------FlowPilotBoundaryTest"
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="test.wav"\r\n'
        f"Content-Type: audio/wav\r\n\r\n"
        f"{'A' * 2048}\r\n"
        f"--{boundary}--\r\n"
    ).encode("utf-8")

    with patch("engine.server.MAX_AUDIO_UPLOAD_BYTES", 512):
        req_oversized = urllib.request.Request(
            "http://127.0.0.1:8765/v1/audio/transcriptions",
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                **authorized
            }
        )
        try:
            urllib.request.urlopen(req_oversized)
            raise AssertionError("Oversized audio upload unexpectedly succeeded")
        except urllib.error.HTTPError as exc:
            assert exc.code == 413, f"Expected 413 Payload Too Large, got {exc.code}"
            print("  Oversized audio upload rejected with HTTP 413 as expected.")

    # Verify /v1/audio/transcriptions forwards explicit language to STT & ContextProcessor
    recorded_calls = {}

    def fake_transcribe(audio_data, **kwargs):
        recorded_calls["stt_kwargs"] = kwargs
        return {"text": "cześć", "detected_language": "pl"}

    def fake_process(raw_text, **kwargs):
        recorded_calls["proc_kwargs"] = kwargs
        return "Cześć."

    lang_body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="test.wav"\r\n'
        f"Content-Type: audio/wav\r\n\r\n"
        f"{'A' * 64}\r\n"
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="language"\r\n\r\n'
        f"pl\r\n"
        f"--{boundary}--\r\n"
    ).encode("utf-8")

    with patch.object(orchestrator.stt, "transcribe", side_effect=fake_transcribe), \
         patch.object(orchestrator.processor, "process", side_effect=fake_process):
        req_lang = urllib.request.Request(
            "http://127.0.0.1:8765/v1/audio/transcriptions",
            data=lang_body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                **authorized
            }
        )
        lang_res = urllib.request.urlopen(req_lang)
        assert lang_res.status == 200, lang_res.status
        lang_data = json.loads(lang_res.read().decode())
        assert lang_data == {"text": "Cześć."}, lang_data
        assert recorded_calls.get("stt_kwargs", {}).get("language") == "pl", recorded_calls
        assert recorded_calls.get("proc_kwargs", {}).get("language") == "pl", recorded_calls
        print("  /v1/audio/transcriptions forwarded language='pl' to STT & ContextProcessor.")

    # 3. Test WebSocket connection and events
    print("\n[Step 3] Testing WebSocket (/ws) communication...")
    uri = "ws://127.0.0.1:8765/ws"
    rejected = False
    try:
        async with websockets.connect(uri) as unauthenticated:
            await unauthenticated.recv()
    except Exception:
        rejected = True
    assert rejected, "Unauthenticated WebSocket unexpectedly received data"
    async with websockets.connect(uri, subprotocols=[f"flowpilot-token.{TEST_API_TOKEN}"]) as ws:
        # Receive initial state
        initial_msg = await asyncio.wait_for(ws.recv(), timeout=3.0)
        initial_data = json.loads(initial_msg)
        print(f"  Received event: '{initial_data.get('state')}' (is_recording={initial_data.get('is_recording')})")
        assert initial_data.get("state") == "connected", "Initial event was not 'connected'"
        assert initial_data.get("is_muted") is False, "Initial API state must report an unmuted session"

        # Send start recording action
        print("\n[Step 4] Sending WebSocket action: 'start'...")
        await ws.send(json.dumps({"action": "start"}))

        # Expect starting and/or listening event (drain intermediate events)
        listening_received = False
        for _ in range(10):
            listening_msg = await asyncio.wait_for(ws.recv(), timeout=3.0)
            listening_data = json.loads(listening_msg)
            print(f"  Received event: '{listening_data.get('state')}' (target={listening_data.get('target_app')})")
            if listening_data.get("state") == "listening":
                listening_received = True
                break
            elif listening_data.get("state") in ("starting", "audio_level"):
                continue
            else:
                break
        assert listening_received, f"Did not receive 'listening' state (got '{listening_data.get('state')}')"

        # Receive at least one audio level event
        print("\n[Step 5] Listening for real-time RMS audio level packets...")
        # A known in-process frame drives the recorder callback in both local
        # and CI runs. The virtual stream never opens a physical microphone.
        from engine.server import orchestrator
        # Supply enough real callback frames for the recorder's minimum duration.
        # The mock stream deliberately has no background callback thread.
        frame = np.full((int(orchestrator.recorder.capture_sample_rate * 0.5), 1), 0.05, dtype=np.float32)
        orchestrator.recorder._audio_callback(frame, len(frame), None, None)
        received_levels = 0
        for _ in range(5):
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=2.0)
                data = json.loads(msg)
                if data.get("state") == "audio_level":
                    received_levels += 1
                    print(f"  RMS Level packet: {data.get('level')}")
                    break
            except asyncio.TimeoutError:
                break

        print(f"  Total audio level packets received: {received_levels}")
        assert received_levels > 0, "No audio level packets received during active recording!"

        # Send stop recording action
        print("\n[Step 6] Sending WebSocket action: 'stop'...")
        await ws.send(json.dumps({"action": "stop"}))

        # A queued audio-level packet may precede the stop event. Consume it
        # without waiting long enough to trip the microphone stall watchdog.
        stop_state = None
        for _ in range(5):
            proc_msg = await asyncio.wait_for(ws.recv(), timeout=5.0)
            proc_data = json.loads(proc_msg)
            stop_state = proc_data.get("state")
            print(f"  Received event: '{stop_state}'")
            if stop_state == "audio_level":
                continue
            break
        assert stop_state in ("stopping", "processing", "transcribing"), f"Unexpected stop event: {stop_state}"

    print("\n[RESULT] UI-to-backend REST API & WebSocket pipeline PASSED.")
    return True

def test_api_and_websocket_pipeline():
    global test_server
    t = threading.Thread(target=run_test_server, daemon=True)
    t.start()
    success = False
    try:
        # This suite measures API control flow. A declared virtual input keeps
        # hosted CI deterministic without permitting a production default mic
        # fallback when no endpoint exists.
        fake_devices = [{"index": 0, "name": "API Test Input", "host_api": "Windows WASAPI", "max_input_channels": 1}]

        def virtual_input_stream(**kwargs):
            # Like a working driver, the stream delivers audio once started; FlowPilot
            # reports "listening" only after the first frames arrive.
            stream = MagicMock()
            stream.active = True
            callback = kwargs.get("callback")
            frames = max(1, int(kwargs.get("samplerate", 16000)) // 100)
            channels = int(kwargs.get("channels", 1))
            stream.start.side_effect = lambda: callback and callback(
                np.zeros((frames, channels), dtype=np.float32), frames, None, None)
            return stream

        with patch("engine.audio_devices.get_audio_input_devices", return_value=fake_devices), \
             patch("engine.audio_devices.sd.default.device", [0, -1]), \
             patch("engine.audio_recorder.sd.InputStream", side_effect=virtual_input_stream):
            success = asyncio.run(client_test())
    finally:
        if test_server:
            test_server.should_exit = True
        try:
            from engine.server import orchestrator
            if orchestrator:
                orchestrator.stop()
        except Exception:
            pass
        t.join(timeout=2.0)
        TEST_CONFIG_FILE.unlink(missing_ok=True)
    assert success is True

if __name__ == "__main__":
    test_api_and_websocket_pipeline()
    sys.exit(0)
