import json

import pytest

from autoswitcher.accounts import ensure_links, mirror_ui_state


def test_ensure_links_shares_history_and_is_idempotent(tmp_path):
    base, cfg = tmp_path / "base", tmp_path / "acct"
    base.mkdir()
    (base / "CLAUDE.md").write_text("rules")
    assert ensure_links(str(cfg), str(base)) == []
    assert ensure_links(str(cfg), str(base)) == []
    (cfg / "projects" / "s.jsonl").write_text("x")
    assert (base / "projects" / "s.jsonl").read_text() == "x"
    assert (cfg / "CLAUDE.md").read_text() == "rules"
    assert not (cfg / "skills").exists()  # link-if-present only


def test_ensure_links_never_replaces_a_real_file(tmp_path):
    base, cfg = tmp_path / "base", tmp_path / "acct"
    base.mkdir()
    cfg.mkdir()
    (base / "settings.json").write_text("{}")
    (cfg / "settings.json").write_text('{"own": true}')
    assert ensure_links(str(cfg), str(base)) == ["settings.json"]
    assert (cfg / "settings.json").read_text() == '{"own": true}'


def _cfg(tmp_path, name, data):
    d = tmp_path / name
    d.mkdir()
    if data is not None:
        (d / ".claude.json").write_text(data if isinstance(data, str) else json.dumps(data))
    return d


def test_mirror_copies_onboarding_and_trust_for_cwd_and_its_ancestors_only(tmp_path):
    src = _cfg(tmp_path, "a", {"hasCompletedOnboarding": True, "projects": {"/w": {"hasTrustDialogAccepted": True}, "/w/p": {"hasTrustDialogAccepted": True}, "/other": {"hasTrustDialogAccepted": True}}})
    original = {"oauthAccount": {"x": 1}, "projects": {"/w/p": {"allowedTools": ["Bash"]}}}
    dst = _cfg(tmp_path, "b", original)
    assert mirror_ui_state(str(src), str(dst), "/w/p") is True
    got = json.loads((dst / ".claude.json").read_text())
    assert got["oauthAccount"] == {"x": 1} and got["hasCompletedOnboarding"] is True
    assert got["projects"] == {"/w/p": {"allowedTools": ["Bash"], "hasTrustDialogAccepted": True}, "/w": {"hasTrustDialogAccepted": True}}
    assert json.loads((dst / ".claude.json.autoswitch-backup").read_text()) == original


def test_mirror_does_not_write_when_target_already_has_the_state(tmp_path):
    state = {"hasCompletedOnboarding": True, "projects": {"/w": {"hasTrustDialogAccepted": True}}}
    src, dst = _cfg(tmp_path, "a", state), _cfg(tmp_path, "b", state)
    before = (dst / ".claude.json").stat().st_mtime_ns
    assert mirror_ui_state(str(src), str(dst), "/w") is False
    assert (dst / ".claude.json").stat().st_mtime_ns == before
    assert not (dst / ".claude.json.autoswitch-backup").exists()


def test_mirror_refuses_to_rewrite_a_file_it_cannot_parse(tmp_path):
    src = _cfg(tmp_path, "a", {"hasCompletedOnboarding": True})
    dst = _cfg(tmp_path, "b", "{not json")
    with pytest.raises(ValueError):
        mirror_ui_state(str(src), str(dst), "/w")
    assert (dst / ".claude.json").read_text() == "{not json"
