import json
import time

from autoswitcher import store
from autoswitcher.domain import Usage, Window
from conftest import limits


def seed(world):
    now = int(time.time())
    world.scenario({"acct-b": {"logged_in": False}})
    store.write_usage("acct-a", Usage(now - 120, "statusline", Window(50, now + 3600), Window(20, now + 86400)))
    # acct-b's five-hour window has already reset, so it counts as empty.
    store.write_usage("acct-b", Usage(now - 7200, "oauth_api", Window(99, now - 10), None))
    store.set_cooldown("acct-b", now + 600, "rate_limit")
    return now


def test_status_json_reports_each_account_from_stored_state(world):
    now = seed(world)
    r = world.cli("status", "--json")
    assert r.returncode == 0
    out = json.loads(r.stdout)
    a, b = out["accounts"]
    assert (a["account"], a["logged_in"], a["plan"], a["source"]) == ("acct-a", True, "max", "statusline")
    assert a["five_hour"] == {"used_percentage": 50, "resets_at": now + 3600}
    assert (b["logged_in"], b["five_hour"]["used_percentage"], b["seven_day"]) == (False, 0, None)
    assert b["cooldown"]["reason"] == "rate_limit"
    assert out["next"] == "acct-a"


def test_status_table_shows_login_and_next_account_but_no_emails(world):
    seed(world)
    r = world.cli("status")
    assert r.returncode == 0
    assert "logged out" in r.stdout and "50%" in r.stdout
    assert "would start on: acct-a" in r.stdout
    assert "@" not in r.stdout


def test_to_without_a_running_session_fails(world):
    r = world.cli("to", "acct-b")
    assert r.returncode == 1
    assert "no running" in r.stderr


def test_manual_switch_moves_an_idle_session_at_the_next_prompt(world):
    world.start("--account", "acct-a", "p1")
    world.wait_log("acct-a", "stop")
    r = world.cli("to", "acct-b")
    assert r.returncode == 0, r.stderr
    world.wait_armed("acct-b")
    world.send("p2")
    world.wait_log("acct-b", "prompt", prompt="p2")
    world.wait_phases("begin", "commit")
    assert world.journal()[0]["reason"] == "manual request"


def test_add_logs_in_a_new_managed_account_and_links_shared_history(world):
    world.scenario({"work": {"logged_in": False}})
    r = world.cli("add", "work")
    assert r.returncode == 1  # the fake login does not log in
    assert world.entries("work", "auth", args=["login"])
    d = store.home() / "accounts" / "work"
    assert (d / "projects").resolve() == (world.base / "projects").resolve()
    assert store.load_config().account("work").config_dir == str(d)


def test_help_explains_both_modes_and_moving_a_session(world):
    for flag in ("help", "-h", "--help"):
        r = world.cli(flag)
        assert r.returncode == 0
        assert "asw -m" in r.stdout and "asw to" in r.stdout and "asw add" in r.stdout
    assert not world.log()  # help never starts claude


def test_manual_mode_never_switches_on_its_own_but_follows_asw_to(world):
    world.scenario({"acct-a": {"turns": [{"rate_limits": limits(92)}, {}, {}]}})
    world.start("-m", "-a", "acct-a", "p1")
    world.wait_log("acct-a", "stop")
    world.settle()
    assert world.armed() is None
    world.send("p2")
    world.wait_log("acct-a", "prompt", prompt="p2")
    world.settle()
    assert world.armed() is None and world.phases() == []
    assert world.cli("to", "acct-b").returncode == 0
    world.wait_armed("acct-b")
    world.send("p3")
    world.wait_log("acct-b", "prompt", prompt="p3")
    world.wait_phases("begin", "commit")


def test_help_follows_the_system_language(world):
    cases = {"ko_KR.UTF-8": "자동 모드", "zh_CN.UTF-8": "自动模式", "en_US.UTF-8": "Auto mode", "C": "Auto mode"}
    for lang, marker in cases.items():
        r = world.cli("help", LANG=lang, LC_ALL="", LC_MESSAGES="")
        assert marker in r.stdout, lang


def test_the_plain_claude_sign_in_can_be_an_account(world):
    # Its .claude.json is ~/.claude.json, so trust has to be carried in and out of that file.
    assert world.cli("add", "main", "--config-dir", "~/.claude").returncode == 0
    world.start("-a", "acct-a", "p1")
    world.wait_log("acct-a", "stop")
    assert world.cli("to", "main").returncode == 0
    world.wait_armed("main")
    world.send("p2")
    world.wait_log("default", "prompt", prompt="p2")
    world.wait_phases("begin", "commit")
    assert world.cli("to", "acct-b").returncode == 0
    world.wait_armed("acct-b")
    world.send("p3")
    world.wait_log("acct-b", "prompt", prompt="p3")
    world.wait_phases("begin", "commit", "begin", "commit")
