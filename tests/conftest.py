import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from autoswitcher import store


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    """No test may see the real HOME, ~/.claude, ~/.autoswitcher or a parent claude session."""
    for k in list(os.environ):
        if k.startswith(("CLAUDE", "ANTHROPIC", "AUTOSWITCH", "FAKE_CLAUDE")):
            monkeypatch.delenv(k)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("AUTOSWITCH_HOME", str(tmp_path / "as"))
    (tmp_path / "home").mkdir()
    return tmp_path


FAKE = Path(__file__).with_name("fake_claude.py")
ACCOUNTS = ("acct-a", "acct-b")


def wait_for(pred, what, timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        value = pred()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


def limits(five_hour):
    now = int(time.time())
    return {"five_hour": {"used_percentage": five_hour, "resets_at": now + 3600}, "seven_day": {"used_percentage": 10, "resets_at": now + 86400}}


class World:
    def __init__(self, root: Path):
        self.bin = root / "bin"
        self.bin.mkdir()
        claude = self.bin / "claude"
        claude.write_text(f"#!{sys.executable}\n" + FAKE.read_text())
        claude.chmod(0o755)
        self.work = Path(os.path.realpath(root)) / "work"
        self.work.mkdir()
        self.log_path = root / "fake.log"
        self.scenario_path = root / "scenario.json"
        self.scenario({})
        self.base = root / "home" / ".claude"
        self.dirs = {n: store.home() / "accounts" / n for n in ACCOUNTS}
        for name, d in self.dirs.items():
            d.mkdir(parents=True)
            (d / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": f"secret-{name}"}}))
        # Only acct-a trusts the work folder; a switch has to carry that over or acct-b never runs hooks.
        (self.dirs["acct-a"] / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "projects": {str(self.work): {"hasTrustDialogAccepted": True}}}))
        (self.dirs["acct-b"] / ".claude.json").write_text(json.dumps({"oauthAccount": {"accountUuid": "b"}}))
        store.save_config(store.Config(accounts=tuple(store.Account(n, str(d)) for n, d in self.dirs.items()), base_config_dir=str(self.base)))
        self.proc = None

    def scenario(self, data):
        self.scenario_path.write_text(json.dumps(data))

    def env(self, **extra):
        return {**os.environ, "PATH": f"{self.bin}:/usr/bin:/bin", "FAKE_CLAUDE_SCENARIO": str(self.scenario_path), "FAKE_CLAUDE_LOG": str(self.log_path), **extra}

    def cli(self, *args, **env):
        return subprocess.run([sys.executable, "-I", "-m", "autoswitcher", *args], cwd=self.work, env=self.env(**env), capture_output=True, text=True, timeout=30)

    def start(self, *args, **env):
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "-m", "autoswitcher", "run", *args],
            cwd=self.work,
            env=self.env(**env),
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )

    def send(self, line):
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def log(self):
        if not self.log_path.exists():
            return []
        return [json.loads(line) for line in self.log_path.read_text().splitlines()]

    def entries(self, account, action, **match):
        return [e for e in self.log() if e["account"] == account and e["action"] == action and all(e.get(k) == v for k, v in match.items())]

    def wait_log(self, account, action, **match):
        return wait_for(lambda: self.entries(account, action, **match), f"{account} {action} {match}")[0]

    def journal(self):
        p = store.home() / "journal.jsonl"
        return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []

    def phases(self):
        return [j["phase"] for j in self.journal()]

    def wait_phases(self, *phases):
        # The supervisor journals on its next poll after the hook, so a fake-claude log line can come first.
        wait_for(lambda: self.phases() == list(phases), f"journal {phases}")

    def armed(self):
        return (store.live_runs().get(self.proc.pid) or {}).get("armed")

    def wait_armed(self, target):
        wait_for(lambda: (self.armed() or {}).get("target") == target, f"armed for {target}")

    def settle(self):
        # Long enough for the supervisor (0.1s poll) to have handled the last Stop.
        time.sleep(0.6)

    def finish(self):
        self.send("/exit")
        code = self.proc.wait(15)
        return code, self.proc.stderr.read()

    def creds(self):
        return {n: hashlib.sha256((d / ".credentials.json").read_bytes()).hexdigest() for n, d in self.dirs.items()}


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    if w.proc and w.proc.poll() is None:
        os.killpg(w.proc.pid, signal.SIGKILL)
        w.proc.wait()
