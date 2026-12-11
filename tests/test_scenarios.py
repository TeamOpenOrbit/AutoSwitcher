"""End-to-end: `autoswitch run` supervising tests/fake_claude.py across two accounts."""

import json
import time

from autoswitcher import store
from conftest import limits, wait_for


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


def test_s2d_target_starts_but_drops_the_handed_off_prompt_so_it_rolls_back(world):
    world.scenario({"acct-a": {"turns": [{"rate_limits": limits(92)}, {}]}, "acct-b": {"fail": "drop_prompt"}})
    world.start("--account", "acct-a", "p1", AUTOSWITCH_HEALTH_TIMEOUT="2")
    world.wait_armed("acct-b")
    world.send("p2")
    world.wait_log("acct-a", "prompt", prompt="p2")
    assert world.entries("acct-b", "session_start")
    assert world.entries("acct-b", "dropped", prompt="p2")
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
    assert "projects" not in json.loads((world.dirs["acct-b"] / ".claude.json").read_text())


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
