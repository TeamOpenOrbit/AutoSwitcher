"""End-to-end: `autoswitch run` supervising tests/fake_claude.py across two accounts."""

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
        self.dirs = {n: store.home() / "accounts" / n for n in ACCOUNTS}
        for name, d in self.dirs.items():
            d.mkdir(parents=True)
            (d / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": f"secret-{name}"}}))
        # Only acct-a trusts the work folder; a switch has to carry that over or acct-b never runs hooks.
        (self.dirs["acct-a"] / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "projects": {str(self.work): {"hasTrustDialogAccepted": True}}}))
        (self.dirs["acct-b"] / ".claude.json").write_text(json.dumps({"oauthAccount": {"accountUuid": "b"}}))
        store.save_config(store.Config(accounts=tuple(store.Account(n, str(d)) for n, d in self.dirs.items()), base_config_dir=str(root / "home" / ".claude")))
        self.proc = None

    def scenario(self, data):
        self.scenario_path.write_text(json.dumps(data))

    def start(self, *args, **env):
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "-m", "autoswitcher", "run", *args],
            cwd=self.work,
            env={**os.environ, "PATH": f"{self.bin}:/usr/bin:/bin", "FAKE_CLAUDE_SCENARIO": str(self.scenario_path), "FAKE_CLAUDE_LOG": str(self.log_path), **env},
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


def first_index(log, account, action):
    return next(i for i, e in enumerate(log) if e["account"] == account and e["action"] == action)


def test_s1_limit_reached_mid_turn_switches_at_the_next_prompt_and_resumes(world):
    world.scenario({"acct-a": {"turns": [{"rate_limits": limits(92), "tool_seconds": 1.0, "background_tasks": []}]}})
    world.start("--account", "acct-a", "p1")
    world.wait_armed("acct-b")
    world.send("p2")
    world.wait_log("acct-b", "prompt", prompt="p2")

    log = world.log()
    assert first_index(log, "acct-a", "tool_done") < first_index(log, "acct-a", "sigterm")
    assert world.entries("acct-a", "blocked", prompt="p2")
    assert not world.entries("acct-a", "prompt", prompt="p2")
    resumed = world.entries("acct-b", "resume")[0]
    assert resumed["session_id"] == world.entries("acct-a", "new_session")[0]["session_id"]
    assert resumed["context_lines"] >= 2
    world.wait_phases("begin", "commit")
    begin = world.journal()[0]
    assert (begin["from"], begin["to"], begin["trigger"], begin["session_id"]) == ("acct-a", "acct-b", "prompt", resumed["session_id"])
    code, _ = world.finish()
    assert code == 0


def test_s1b_background_task_at_stop_defers_the_switch_to_a_later_safe_stop(world):
    world.scenario({"acct-a": {"turns": [{"rate_limits": limits(92), "background_tasks": [{"id": "t1", "type": "shell"}]}, {"background_tasks": []}]}})
    world.start("--account", "acct-a", "p1")
    world.wait_log("acct-a", "stop")
    world.settle()
    assert world.armed() is None
    world.send("p2")
    world.wait_log("acct-a", "prompt", prompt="p2")
    world.wait_armed("acct-b")
    world.send("p3")
    world.wait_log("acct-b", "prompt", prompt="p3")
    world.wait_phases("begin", "commit")


def test_s2_target_dies_on_start_so_the_session_returns_to_the_original_account(world):
    world.scenario({"acct-a": {"turns": [{"rate_limits": limits(92)}, {}]}, "acct-b": {"fail": "exit_on_start"}})
    creds = world.creds()
    world.start("--account", "acct-a", "p1")
    world.wait_armed("acct-b")
    world.send("p2")
    world.wait_log("acct-a", "prompt", prompt="p2")

    session = world.entries("acct-a", "new_session")[0]["session_id"]
    assert world.entries("acct-a", "resume")[0]["session_id"] == session
    world.wait_phases("begin", "rollback", "rolled_back")
    assert store.cooldown("acct-b", time.time())
    assert world.creds() == creds
    code, _ = world.finish()
    assert code == 0


def test_s2b_target_never_reports_session_start_so_it_times_out_and_rolls_back(world):
    world.scenario({"acct-a": {"turns": [{"rate_limits": limits(92)}, {}]}, "acct-b": {"fail": "no_session_start"}})
    world.start("--account", "acct-a", "p1", AUTOSWITCH_HEALTH_TIMEOUT="2")
    world.wait_armed("acct-b")
    world.send("p2")
    world.wait_log("acct-a", "prompt", prompt="p2")
    assert world.entries("acct-b", "sigterm")
    world.wait_phases("begin", "rollback", "rolled_back")


def test_s2c_logged_out_target_is_never_armed(world):
    world.scenario({"acct-a": {"turns": [{"rate_limits": limits(92)}]}, "acct-b": {"logged_in": False}})
    world.start("--account", "acct-a", "p1")
    world.wait_log("acct-a", "stop")
    world.settle()
    assert world.armed() is None
    world.send("p2")
    world.wait_log("acct-a", "prompt", prompt="p2")
    assert "begin" not in world.phases()


def test_dry_run_records_the_decision_and_never_switches(world):
    world.scenario({"acct-a": {"turns": [{"rate_limits": limits(92)}]}})
    world.start("--dry-run", "--account", "acct-a", "p1")
    wait_for(lambda: "dry_run" in world.phases(), "dry_run journal entry")
    world.send("p2")
    world.wait_log("acct-a", "prompt", prompt="p2")
    assert set(world.phases()) == {"dry_run"}
    assert not world.entries("acct-a", "sigterm")


def test_rate_limit_error_switches_at_once_with_the_resume_prompt(world):
    world.scenario({"acct-a": {"turns": [{"stop_failure": "rate_limit"}]}})
    world.start("--account", "acct-a", "p1")
    world.wait_log("acct-b", "prompt", prompt="continue")
    assert world.entries("acct-b", "resume")[0]["session_id"] == world.entries("acct-a", "new_session")[0]["session_id"]
    world.wait_phases("begin", "commit")
    assert world.journal()[0]["trigger"] == "stop_failure"
    assert store.cooldown("acct-a", time.time())


def test_idle_prompt_switches_an_armed_session_without_sending_a_prompt(world):
    world.scenario({"acct-a": {"turns": [{"rate_limits": limits(92)}]}})
    world.start("--account", "acct-a", "p1")
    world.wait_armed("acct-b")
    world.send("/idle")
    world.wait_log("acct-b", "session_start")
    world.wait_phases("begin", "commit")
    assert world.journal()[0]["trigger"] == "idle"
    assert not world.entries("acct-b", "prompt")
    world.send("p2")
    world.wait_log("acct-b", "prompt", prompt="p2")
