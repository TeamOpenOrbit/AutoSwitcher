import json
import os
import stat
import subprocess
import sys

import pytest

from autoswitcher import store


def test_atomic_write_json_is_private_and_leaves_no_temp_files(tmp_path):
    p = store.home() / "usage" / "a.json"
    store.atomic_write_json(p, {"x": 1})
    store.atomic_write_json(p, {"x": 2})
    assert json.loads(p.read_text()) == {"x": 2}
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    assert os.listdir(p.parent) == ["a.json"]


def test_config_defaults_and_round_trip():
    cfg = store.load_config()
    assert cfg.accounts == () and cfg.resume_prompt == "continue"
    store.save_config(store.Config(accounts=(store.Account("a", "/x/a"),)))
    assert store.load_config().account("a").config_dir == "/x/a"


def test_config_rejects_account_names_that_escape_state_dirs():
    store.atomic_write_json(store.home() / "config.json", {"accounts": [{"name": "../x", "config_dir": "/x"}]})
    with pytest.raises(ValueError):
        store.load_config()


def test_live_runs_lists_running_pids_and_drops_dead_ones():
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    store.atomic_write_json(store.run_dir(os.getpid()) / "state.json", {"account": "a"})
    store.run_dir(dead.pid).mkdir(parents=True)
    assert store.live_runs() == {os.getpid(): {"account": "a"}}
    assert not store.run_dir(dead.pid).exists()
