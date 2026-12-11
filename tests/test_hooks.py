import json
import os
import subprocess
import sys
import time

import pytest

from autoswitcher import store


def run_hook(args, payload, **env):
    return subprocess.run(
        [sys.executable, "-I", "-m", "autoswitcher", *args],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env={**os.environ, **env},
    )


@pytest.fixture
def run_dir(tmp_path):
    d = tmp_path / "run"
    d.mkdir()
    return d


def events(run_dir):
    return [json.loads(line) for line in (run_dir / "events.jsonl").read_text().splitlines()]


def test_hooks_do_nothing_outside_a_supervised_run(tmp_path):
    r = run_hook(["hook", "UserPromptSubmit"], {"prompt": "hi"})
    assert (r.returncode, r.stdout) == (0, "")
    assert not (tmp_path / "as").exists()


def test_prompt_passes_and_is_recorded_when_nothing_is_armed(run_dir):
    r = run_hook(["hook", "UserPromptSubmit"], {"session_id": "s", "prompt": "hi"}, AUTOSWITCH_RUN_DIR=str(run_dir), AUTOSWITCH_GEN="3")
    assert (r.returncode, r.stdout) == (0, "")
    assert events(run_dir) == [{"gen": 3, "event": "UserPromptSubmit", "session_id": "s", "transcript_path": None, "blocked": False}]


def test_armed_run_blocks_the_prompt_and_hands_it_to_the_supervisor(run_dir):
    store.atomic_write_json(run_dir / "armed.json", {"target": "b", "reason": "x"})
    r = run_hook(["hook", "UserPromptSubmit"], {"session_id": "s", "prompt": "next step"}, AUTOSWITCH_RUN_DIR=str(run_dir))
    out = json.loads(r.stdout)
    assert out["decision"] == "block"
    assert out["hookSpecificOutput"] == {"hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True}
    assert events(run_dir) == [{"gen": 0, "event": "handoff", "session_id": "s", "transcript_path": None, "target": "b", "prompt": "next step"}]


def test_stop_without_background_tasks_field_is_recorded_as_unknown(run_dir):
    run_hook(["hook", "Stop"], {"session_id": "s"}, AUTOSWITCH_RUN_DIR=str(run_dir))
    run_hook(["hook", "Stop"], {"session_id": "s", "background_tasks": []}, AUTOSWITCH_RUN_DIR=str(run_dir))
    assert [e["background_tasks"] for e in events(run_dir)] == [None, []]


def test_broken_input_never_fails_claude(run_dir):
    r = subprocess.run([sys.executable, "-I", "-m", "autoswitcher", "hook", "Stop"], input="not json", capture_output=True, text=True, env={**os.environ, "AUTOSWITCH_RUN_DIR": str(run_dir)})
    assert (r.returncode, r.stdout) == (0, "")


def test_statusline_records_usage_and_keeps_the_users_own_statusline(run_dir):
    resets = int(time.time()) + 600
    payload = {"rate_limits": {"five_hour": {"used_percentage": 42, "resets_at": resets}}}
    r = run_hook(["statusline"], payload, AUTOSWITCH_RUN_DIR=str(run_dir), AUTOSWITCH_ACCOUNT="a", AUTOSWITCH_ORIG_STATUSLINE="echo mine; cat >/dev/null")
    assert r.stdout == "mine\n"
    u = store.read_usage("a")
    assert (u.five_hour.used_percentage, u.five_hour.resets_at, u.source) == (42, resets, "statusline")
