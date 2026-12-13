"""The unofficial OAuth usage endpoint. The only module that knows it or the keychain naming rule.

Reads an access token and never refreshes or writes one. If the endpoint changes, only this file changes.
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Optional, Union

from autoswitcher.accounts import is_default
from autoswitcher.domain import WINDOWS, Usage, Window

URL = "https://api.anthropic.com/api/oauth/usage"


def keychain_service(config_dir: str) -> str:
    if is_default(config_dir):
        return "Claude Code-credentials"  # the plain `claude` sign-in, see accounts.claude_env
    digest = hashlib.sha256(unicodedata.normalize("NFC", config_dir).encode()).hexdigest()
    return f"Claude Code-credentials-{digest[:8]}"


def read_token(config_dir: str) -> Optional[dict]:
    """claudeAiOauth {accessToken, expiresAt (ms)} that claude stored for this config dir."""
    if sys.platform == "darwin":
        user = os.environ.get("USER") or getpass.getuser()
        cmd = ["/usr/bin/security", "find-generic-password", "-a", user, "-s", keychain_service(config_dir), "-w"]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        raw = r.stdout if r.returncode == 0 else ""
    else:
        try:
            raw = (Path(config_dir) / ".credentials.json").read_text()
        except OSError:
            return None
    try:
        oauth = json.loads(raw).get("claudeAiOauth")
    except (ValueError, AttributeError):
        return None
    return oauth if isinstance(oauth, dict) else None


def fetch(config_dir: str) -> Union[Usage, str]:
    """Usage for the account logged in at config_dir, or a short error (never containing the token)."""
    now = time.time()
    oauth = read_token(config_dir)
    if not oauth or not oauth.get("accessToken"):
        return "no token"
    if float(oauth.get("expiresAt") or 0) / 1000 <= now:
        return "token expired"
    req = urllib.request.Request(
        os.environ.get("AUTOSWITCH_USAGE_URL", URL),
        headers={"Authorization": f"Bearer {oauth['accessToken']}", "anthropic-beta": "oauth-2025-04-20"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.load(r)
    except urllib.error.HTTPError as e:
        return f"HTTP {e.code}"
    except (OSError, ValueError) as e:
        return f"request failed ({type(e).__name__})"
    return Usage(observed_at=int(now), source="oauth_api", **{w: _window(body.get(w)) for w in WINDOWS})


def _window(raw) -> Optional[Window]:
    try:
        # fromisoformat accepts a trailing "Z" only from Python 3.11.
        resets = datetime.fromisoformat(str(raw["resets_at"]).replace("Z", "+00:00"))
        return Window(float(raw["utilization"]), int(resets.timestamp()))
    except (KeyError, TypeError, ValueError):
        return None
