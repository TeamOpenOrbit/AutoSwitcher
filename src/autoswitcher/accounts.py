"""Per-account CLAUDE_CONFIG_DIRs that share session history through symlinks."""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

from autoswitcher.store import atomic_write_json, read_json

# Linked from a managed account dir to base_config_dir, so every account resumes the same transcripts.
SHARED_DIRS = ("projects", "todos", "file-history", "plans", "paste-cache", "shell-snapshots", "session-env", "tasks", "transcripts")
SHARED_FILES = ("history.jsonl",)
SHARED_IF_PRESENT = ("settings.json", "CLAUDE.md", "keybindings.json", "agents", "commands", "skills", "rules", "plugins", "hooks", "output-styles")


def ensure_links(config_dir: str, base: str) -> list[str]:
    """Link the shared entries; returns the names held by a real file or a foreign link, which stay untouched."""
    cfg, base_dir = Path(config_dir), Path(base)
    cfg.mkdir(mode=0o700, parents=True, exist_ok=True)
    for d in SHARED_DIRS:
        (base_dir / d).mkdir(parents=True, exist_ok=True)
    for f in SHARED_FILES:
        (base_dir / f).touch()
    diverged = []
    for name in (*SHARED_DIRS, *SHARED_FILES, *SHARED_IF_PRESENT):
        target = base_dir / name
        if not os.path.lexists(target):
            continue
        link = cfg / name
        with contextlib.suppress(FileExistsError):
            link.symlink_to(target)
        if not (link.is_symlink() and os.readlink(link) == str(target)):
            diverged.append(name)
    return diverged


def is_default(config_dir: str) -> bool:
    return os.path.realpath(config_dir) == os.path.realpath(os.path.expanduser("~/.claude"))


def claude_env(config_dir: str, env: Optional[dict] = None) -> dict:
    """Environment that runs claude on this config dir.

    The plain `claude` sign-in is read only when CLAUDE_CONFIG_DIR is unset: setting it, even to
    ~/.claude, makes claude look in a per-path Keychain item and report "not logged in".
    """
    env = dict(os.environ if env is None else env)
    if is_default(config_dir):
        env.pop("CLAUDE_CONFIG_DIR", None)
    else:
        env["CLAUDE_CONFIG_DIR"] = config_dir
    return env


def global_config(config_dir: str) -> Path:
    """The .claude.json that holds this config dir's sign-in, trust and onboarding."""
    return Path.home() / ".claude.json" if is_default(config_dir) else Path(config_dir) / ".claude.json"


def auth_status(config_dir: str) -> Optional[dict]:
    """`claude auth status --json` for that dir: {"loggedIn", "subscriptionType", ...}, or None if it can't run."""
    try:
        r = subprocess.run(
            ["claude", "auth", "status", "--json"],
            env=claude_env(config_dir),
            capture_output=True,
            text=True,
            timeout=15,
        )
        out = json.loads(r.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    return out if isinstance(out, dict) else None


def mirror_ui_state(src_cfg: str, dst_cfg: str, cwd: str) -> bool:
    """Copy onboarding and folder trust for `cwd` into dst's .claude.json.

    Without trust the target claude shows a dialog and runs no hooks, so the switch
    could never prove itself. Raises ValueError rather than rewrite a file it can't parse.
    """
    try:
        src = read_json(global_config(src_cfg), {})
    except ValueError:
        src = {}
    path = global_config(dst_cfg)
    dst = read_json(path, {})
    if not isinstance(dst, dict) or not isinstance(dst.get("projects", {}), dict):
        raise ValueError(f"{path}: unexpected shape")
    changed = False
    if src.get("hasCompletedOnboarding") and not dst.get("hasCompletedOnboarding"):
        dst["hasCompletedOnboarding"] = True
        changed = True
    for k, v in (src.get("projects") or {}).items():
        if not (isinstance(v, dict) and v.get("hasTrustDialogAccepted") is True and Path(cwd).is_relative_to(k)):
            continue
        entry = dst.setdefault("projects", {}).setdefault(k, {})
        if isinstance(entry, dict) and not entry.get("hasTrustDialogAccepted"):
            entry["hasTrustDialogAccepted"] = True
            changed = True
    if changed:
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + ".autoswitch-backup"))
        atomic_write_json(path, dst)
    return changed
