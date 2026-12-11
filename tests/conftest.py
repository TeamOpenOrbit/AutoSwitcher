import os

import pytest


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
