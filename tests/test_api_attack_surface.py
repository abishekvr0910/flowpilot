"""Red-team regression: the optional local API under attack-shaped requests.

Runs the real FastAPI app in-process without starting the engine (no lifespan),
so every request below is answered by the auth middleware, the router, or the
static-file allowlist alone. Each case was probed live on 2026-12-10 and these
are the observed answers.

Threat model: a malicious web page in the user's browser, including a DNS
rebinding page whose hostname resolves to 127.0.0.1. Such a page controls its
Origin and Host, but never learns the token: the web companion asks the user
for it and the server never serves it.
"""

import os
import secrets
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

_TMP = tempfile.TemporaryDirectory(prefix="flowpilot-api-attack-")
os.environ["FLOWPILOT_CONFIG_DIR"] = _TMP.name
os.environ["FLOWPILOT_CONFIG_FILE"] = str(Path(_TMP.name) / "config.json")
os.environ["FLOWPILOT_HEADLESS"] = "1"
TOKEN = secrets.token_hex(24)
os.environ["FLOWPILOT_API_TOKEN"] = TOKEN

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from engine.server import app

REBIND = {"Host": "evil.example:8765", "Origin": "http://evil.example:8765"}


@pytest.fixture(scope="module")
def client():
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/config"),
    ("POST", "/api/toggle"),
    ("GET", "/api/history"),
    ("DELETE", "/api/history"),
    ("GET", "/v1/models"),
])
def test_dns_rebinding_page_without_token_is_refused(client, method, path):
    response = client.request(method, path, headers=REBIND)
    assert response.status_code == 401


def test_wrong_or_misplaced_token_is_refused(client):
    assert client.get("/api/config", headers={"Authorization": "Bearer " + "x" * 48}).status_code == 401
    assert client.get("/api/config", headers={"Authorization": TOKEN}).status_code == 401
    assert client.get(f"/api/config?token={TOKEN}").status_code == 401


def test_cross_origin_request_with_the_right_token_is_refused(client):
    response = client.get("/api/config", headers={
        "Authorization": f"Bearer {TOKEN}", "Origin": "https://evil.example"})
    assert response.status_code == 403


def test_path_tricks_never_reach_a_handler(client):
    assert client.get("/API/config").status_code == 404
    assert client.get("//api/config").status_code == 404
    assert client.get("/%61pi/config").status_code == 401


@pytest.mark.parametrize("path", [
    "/../engine/config.py",
    "/..%2f..%2fengine%2fconfig.py",
    "/%2e%2e/%2e%2e/README.md",
    "/theme_overlay.py",
    "/..\\..\\engine\\server.py",
])
def test_static_mount_never_serves_source_or_escapes_ui(client, path):
    assert client.get(path).status_code in (403, 404)


def test_static_mount_still_serves_the_web_companion(client):
    assert client.get("/app.js").status_code == 200


@pytest.mark.parametrize("label,headers,protocol", [
    ("no token", {}, None),
    ("rebinding origin, wrong token", REBIND, "flowpilot-token.nope"),
    ("foreign origin, right token", {"Origin": "https://evil.example"}, f"flowpilot-token.{TOKEN}"),
])
def test_websocket_refuses_without_token_and_same_origin(client, label, headers, protocol):
    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect("/ws", headers=headers,
                                      subprotocols=[protocol] if protocol else None):
            pass
    assert closed.value.code == 1008, label


if __name__ == "__main__":
    sys.exit(int(pytest.main([__file__, "-q"])))
