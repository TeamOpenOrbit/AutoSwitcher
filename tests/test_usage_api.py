import json
import os
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from autoswitcher import usage_api
from autoswitcher.domain import Window

BODY = {
    "five_hour": {"utilization": 37.0, "resets_at": "2026-12-11T18:00:00Z"},
    "seven_day": {"utilization": 12.5, "resets_at": "2026-12-15T09:30:00.123+00:00"},
}


@pytest.fixture
def server(monkeypatch):
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.headers)
            data = json.dumps(BODY).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setenv("AUTOSWITCH_USAGE_URL", f"http://127.0.0.1:{httpd.server_port}/api/oauth/usage")
    yield seen
    httpd.shutdown()


def stub_token(monkeypatch, expires_in):
    tok = {"accessToken": "tok-123", "expiresAt": int((time.time() + expires_in) * 1000)}
    monkeypatch.setattr(usage_api, "read_token", lambda config_dir: tok)


def test_fetch_reads_both_windows_with_the_oauth_beta_header(server, monkeypatch):
    stub_token(monkeypatch, 3600)
    u = usage_api.fetch("/cfg/a")
    assert u.source == "oauth_api"
    assert u.five_hour == Window(37.0, 1797012000)
    assert u.seven_day == Window(12.5, 1797327000)
    assert server[0]["Authorization"] == "Bearer tok-123"
    assert server[0]["anthropic-beta"] == "oauth-2025-04-20"


def test_expired_token_is_reported_and_never_sent(server, monkeypatch):
    stub_token(monkeypatch, -1)
    assert usage_api.fetch("/cfg/a") == "token expired"
    assert server == []


def test_the_plain_sign_in_has_the_unsuffixed_keychain_item(tmp_path):
    assert usage_api.keychain_service(os.path.expanduser("~/.claude")) == "Claude Code-credentials"
    assert re.fullmatch(r"Claude Code-credentials-[0-9a-f]{8}", usage_api.keychain_service(str(tmp_path)))
