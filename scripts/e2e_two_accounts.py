"""Move a real session between two signed-in accounts, then make a move fail and roll back.

This one spends usage: four short haiku turns, three on A and one on B.

    uv run python scripts/e2e_two_accounts.py CONFIG_DIR_A CONFIG_DIR_B

Use ~/.claude for the sign-in of a plain `claude`. The script keeps its own AUTOSWITCH_HOME in a
temp folder and works in a new temp folder, so it leaves behind only what Claude Code itself keeps:
trust for that folder in both accounts' .claude.json (B's is backed up first) and two sessions in
~/.claude/projects. It prints no email and no token.

1. switch: a turn on A, `asw to b`, the next prompt runs on B in the same session (begin, commit).
2. rollback: the same, with CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG removed by a `claude` shim. B shows
   "This session belongs to another account", so the session returns to A with the same prompt
   (begin, rollback, rolled_back).
"""

from __future__ import annotations

import json
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(os.path.realpath(tempfile.mkdtemp(prefix="autoswitch-e2e-")))
HOME, WORK, SHIM = ROOT / "home", ROOT / "work", ROOT / "shim"
ANSI = re.compile(rb"\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b[@-_]")
ASW = [sys.executable, "-I", "-m", "autoswitcher"]


def env(**extra: str) -> dict:
    e = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC", "ORCA", "AUTOSWITCH"))}
    return {**e, "AUTOSWITCH_HOME": str(HOME), "TERM": "xterm-256color", **extra}


def asw(*args: str) -> str:
    r = subprocess.run([*ASW, *args], env=env(), capture_output=True, text=True, timeout=60)
    return (r.stdout + r.stderr).strip()


def jsonl(path: Path) -> list[dict]:
    try:
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    except FileNotFoundError:
        return []


class Session:
    """`asw` in a PTY. The PTY is read all the time: claude stops when its output buffer is full."""

    def __init__(self, e: dict):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(WORK)
            os.execve(ASW[0], [*ASW, "-a", "a", "--model", "haiku"], e)
        self.raw, self.code, self.events = b"", None, []

    def pump(self, secs: float) -> None:
        end = time.time() + secs
        while time.time() < end and self.code is None:
            if select.select([self.fd], [], [], 0.1)[0]:
                try:
                    self.raw += os.read(self.fd, 65536)
                except OSError:
                    pass
            done, status = os.waitpid(self.pid, os.WNOHANG)
            if done:
                self.code = os.waitstatus_to_exitcode(status)
        if self.code is None:  # the supervisor deletes its run dir when it exits
            self.events = jsonl(HOME / "runs" / str(self.pid) / "events.jsonl") or self.events

    def screen(self, since: int = 0) -> str:
        return re.sub(r"\s+", "", ANSI.sub(b"", self.raw[since:]).decode("utf-8", "replace")).lower()

    def wait(self, pred, secs: float) -> bool:
        end = time.time() + secs
        while time.time() < end and self.code is None and not pred():
            self.pump(0.3)
        return bool(pred())

    def send(self, text: str) -> None:
        os.write(self.fd, text.encode())
        self.pump(1.0)
        os.write(self.fd, b"\r")
        self.pump(0.5)

    def seen(self, gen_event: tuple[int, str]) -> bool:
        return gen_event in [(e["gen"], e["event"]) for e in self.events]

    def close(self) -> None:
        if self.code is None:
            os.kill(self.pid, signal.SIGTERM)
            self.pump(15)
        if self.code is None:
            os.kill(self.pid, signal.SIGKILL)
            os.waitpid(self.pid, 0)


def answers(transcript: str) -> list[str]:
    out = []
    for m in jsonl(Path(transcript)):
        if m.get("type") == "assistant":
            out += [c["text"].strip() for c in m.get("message", {}).get("content", []) if c.get("type") == "text"]
    return out


def scenario(name: str, e: dict, want_phases: list[str], want_dialog: bool) -> bool:
    print(f"\n== {name}")
    j0 = len(jsonl(HOME / "journal.jsonl"))
    phases = lambda: [j["phase"] for j in jsonl(HOME / "journal.jsonl")[j0:]]  # noqa: E731
    s = Session(e)
    checks: list[tuple[str, bool]] = []
    try:
        started = lambda: s.seen((1, "SessionStart"))  # noqa: E731
        s.wait(lambda: started() or "trustthisfolder" in s.screen(), 60)
        if not started() and "trustthisfolder" in s.screen():
            text = s.screen()
            if text.rfind("❯no") > text.rfind("❯yes"):  # 2.1.346 selects "No, exit" first
                os.write(s.fd, b"\x1b[B")
                s.pump(0.8)
            s.send("")
        checks.append(("claude started on a", s.wait(started, 30)))
        s.pump(4)
        s.send("Reply with exactly the word ONE and nothing else.")
        checks.append(("turn 1 finished on a", s.wait(lambda: s.seen((1, "Stop")), 120)))
        print("  " + asw("to", "b", "--run", str(s.pid)))
        checks.append(("move armed", s.wait(lambda: (HOME / "runs" / str(s.pid) / "armed.json").exists(), 15)))
        mark = len(s.raw)
        s.send("Reply with exactly the word TWO and nothing else.")
        s.wait(lambda: phases()[-1:] in (["commit"], ["rolled_back"], ["rollback_failed"]), 200)
        last = max(e["gen"] for e in s.events)
        s.wait(lambda: s.seen((last, "Stop")), 120)
        s.pump(2)
        transcript = next(ev["transcript_path"] for ev in reversed(s.events) if ev["event"] == "SessionStart")
        checks += [
            (f"journal {' -> '.join(phases())}", phases() == want_phases),
            ("one session id throughout", len({ev["session_id"] for ev in s.events if ev.get("session_id")}) == 1),
            (f"answers {answers(transcript)}", answers(transcript) == ["ONE", "TWO"]),
            (f"'belongs to another account' shown: {want_dialog}", ("belongstoanotheraccount" in s.screen(mark)) == want_dialog),
        ]
    finally:
        s.close()
    for what, ok in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {what}")
    return all(ok for _, ok in checks) and len(checks) == 7


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    for d in (HOME, WORK, SHIM):
        d.mkdir()
    for name, d in zip("ab", sys.argv[1:]):
        print(re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<email>", asw("add", name, "--config-dir", d)))
    real = shutil.which("claude")
    (SHIM / "claude").write_text(f'#!/bin/sh\nunset CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG\nexec "{real}" "$@"\n')
    (SHIM / "claude").chmod(0o755)
    ok = scenario("switch", env(), ["begin", "commit"], want_dialog=False)
    ok &= scenario("rollback without the dialog bypass", env(PATH=f"{SHIM}:{os.environ['PATH']}"), ["begin", "rollback", "rolled_back"], want_dialog=True)
    print("\n" + asw("status"))
    print(f"\n{'all passed' if ok else 'FAILED'}  (scratch: {ROOT})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
