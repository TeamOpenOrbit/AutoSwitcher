"""Check the installed `claude` against what autoswitch relies on, without any account.

Runs the real binary in a PTY with throwaway, logged-out CLAUDE_CONFIG_DIRs, so it spends no
usage and touches no credentials. Rerun it after a Claude Code update:

    uv run python scripts/check_real_claude.py
"""

from __future__ import annotations

import json
import os
import pty
import select
import sys
import tempfile
import time
from pathlib import Path

from autoswitcher.supervisor import hook_settings


def spawn(cfg: Path, run: Path, work: Path, gen: int, *args: str) -> tuple[int, int]:
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(work)
        for k in [k for k in os.environ if k.startswith(("CLAUDE", "ANTHROPIC", "ORCA"))]:
            os.environ.pop(k)
        os.environ.update(CLAUDE_CONFIG_DIR=str(cfg), AUTOSWITCH_RUN_DIR=str(run), AUTOSWITCH_GEN=str(gen), TERM="xterm-256color")
        os.execvp("claude", ["claude", "--settings", str(run / "settings.json"), *args])
    return pid, fd


def drain(pid: int, fd: int, seconds: float) -> int | None:
    """Keep reading the PTY (claude blocks on a full one) until it exits or time runs out."""
    end = time.time() + seconds
    while time.time() < end:
        if select.select([fd], [], [], 0.1)[0]:
            try:
                os.read(fd, 65536)
            except OSError:
                pass
        done, status = os.waitpid(pid, os.WNOHANG)
        if done:
            return os.waitstatus_to_exitcode(status)
    return None


def stop(pid: int, fd: int) -> int | None:
    os.kill(pid, 15)
    return drain(pid, fd, 10)


def events(run: Path, gen: int) -> list[dict]:
    try:
        return [e for e in map(json.loads, (run / "events.jsonl").read_text().splitlines()) if e["gen"] == gen]
    except FileNotFoundError:
        return []


def config(root: Path, name: str, work: Path, projects: Path | None = None) -> Path:
    cfg = root / name
    cfg.mkdir()
    (cfg / ".claude.json").write_text(json.dumps({"hasCompletedOnboarding": True, "projects": {str(work): {"hasTrustDialogAccepted": True}}}))
    if projects:
        (cfg / "projects").symlink_to(projects)
    return cfg


def main() -> int:
    root = Path(os.path.realpath(tempfile.mkdtemp(prefix="autoswitch-check-")))
    work, run = root / "work", root / "run"
    work.mkdir()
    run.mkdir()
    (run / "settings.json").write_text(json.dumps(hook_settings()))
    a = config(root, "a", work)
    results = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'}  {name}{f'  ({detail})' if detail else ''}")

    pid, fd = spawn(a, run, work, 1)
    drain(pid, fd, 8)
    start = [e for e in events(run, 1) if e["event"] == "SessionStart"]
    check("--settings hooks run: SessionStart recorded", bool(start))
    sid = start[0]["session_id"] if start else ""

    (run / "armed.json").write_text(json.dumps({"target": "b", "reason": "check"}))
    os.write(fd, b"hello")
    drain(pid, fd, 0.5)
    os.write(fd, b"\r")
    drain(pid, fd, 5)
    handoff = [e for e in events(run, 1) if e["event"] == "handoff"]
    check("UserPromptSubmit block hands the prompt over", bool(handoff) and handoff[0]["prompt"] == "hello")
    (run / "armed.json").unlink()
    code = stop(pid, fd)
    check("SIGTERM ends claude", code == 143, f"exit {code}")

    b = config(root, "b", work, projects=a / "projects")
    pid, fd = spawn(b, run, work, 2, "--resume", sid)
    drain(pid, fd, 8)
    resumed = [e for e in events(run, 2) if e["event"] == "SessionStart"]
    check("another config dir sharing projects/ resumes the session", bool(resumed) and resumed[0]["source"] == "resume" and resumed[0]["session_id"] == sid)
    stop(pid, fd)

    c = config(root, "c", work)
    pid, fd = spawn(c, run, work, 3, "--resume", sid)
    code = drain(pid, fd, 8)
    check("without shared projects/ the resume fails and claude exits", code not in (None, 0), f"exit {code}")
    if code is None:
        stop(pid, fd)

    print(f"scratch dir: {root}")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
