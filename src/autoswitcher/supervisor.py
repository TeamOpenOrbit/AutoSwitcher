"""Supervise one claude process: arm a switch at a safe Stop, switch at the next boundary,
prove the new account took the session, or put it back on the original account.

    RUNNING --boundary--> PROBATION(target) --same session started + prompt accepted--> RUNNING(target)
                          PROBATION --exit / deadline / account error--> ROLLBACK(origin)
                          ROLLBACK --same session started + prompt accepted--> RUNNING(origin)
                          ROLLBACK --exit / deadline / account error--> exit 1, print a manual resume command
"""

from __future__ import annotations

import enum
import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from autoswitcher import claude_args, store
from autoswitcher.accounts import auth_status, claude_env, ensure_links, is_default, mirror_ui_state
from autoswitcher.domain import Stay, decide, pick_initial
from autoswitcher.store import Config, read_json

try:
    import termios
except ImportError:  # not on macOS/Linux; the tty is then never touched
    termios = None

ACCOUNT_ERRORS = {"rate_limit", "authentication_failed", "oauth_org_not_allowed", "account_on_hold", "billing_error"}
TOKEN_VARS = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
TURN_EVENTS = {"UserPromptSubmit", "Stop", "StopFailure"}


class Phase(enum.Enum):
    RUNNING = "running"
    PROBATION = "probation"
    ROLLBACK = "rollback"


@dataclass
class Switch:
    """One attempt to move the session, from `begin` to commit, rolled_back or rollback_failed."""

    origin: str
    target: str
    reason: str
    trigger: str  # the boundary that started it: prompt, idle or stop_failure
    prompt: Optional[str]  # handed to every relaunch so it is never lost
    deadline: float = 0.0
    started: bool = False  # the relaunch reported SessionStart for our session


@dataclass
class Run:
    account: str
    phase: Phase = Phase.RUNNING
    gen: int = 0
    session_id: Optional[str] = None
    transcript_path: Optional[str] = None
    last_turn: Optional[dict] = None  # latest UserPromptSubmit / Stop / StopFailure
    armed: Optional[dict] = None  # {target, reason}; mirrored to armed.json for the prompt hook
    request: Optional[dict] = None  # a `switch` request waiting for a safe Stop
    switch: Optional[Switch] = None  # set exactly while phase is not RUNNING

    @property
    def idle_safe(self) -> bool:
        ev = self.last_turn
        return ev is not None and ev["event"] == "Stop" and ev.get("background_tasks") == []


class Exit(Exception):
    def __init__(self, code: int):
        self.code = code


def logged_in(cfg: Config) -> set[str]:
    return {a.name for a in cfg.accounts if (auth_status(a.config_dir) or {}).get("loggedIn")}


def pick_account(cfg: Config, ready: set[str], now: float) -> Optional[str]:
    unavailable = frozenset(n for n in cfg.names if n not in ready or store.cooldown(n, now))
    return pick_initial(cfg.names, {n: store.read_usage(n) for n in cfg.names}, cfg.policy, now, unavailable)


def link_shared(cfg: Config, name: str) -> list[str]:
    """Link a managed account dir to base_config_dir; returns the entries that diverged. User-supplied dirs are left alone."""
    d = cfg.account(name).config_dir
    return ensure_links(d, cfg.base_config_dir) if Path(d).parent == store.home() / "accounts" else []


def hook_settings() -> dict:
    py = f"{shlex.quote(sys.executable)} -I -m autoswitcher"
    hook = lambda event: [{"type": "command", "command": f"{py} hook {event}"}]  # noqa: E731
    hooks = {e: [{"hooks": hook(e)}] for e in ("SessionStart", "UserPromptSubmit", "Stop", "StopFailure")}
    hooks["Notification"] = [{"matcher": "idle_prompt", "hooks": hook("Notification")}]
    return {"hooks": hooks, "statusLine": {"type": "command", "command": f"{py} statusline"}}


def orig_statusline(cwd: str, cfg_dir: str) -> Optional[str]:
    for p in (Path(cwd, ".claude", "settings.local.json"), Path(cwd, ".claude", "settings.json"), Path(cfg_dir, "settings.json")):
        try:
            cmd = (read_json(p) or {}).get("statusLine", {}).get("command")
        except (ValueError, AttributeError):
            continue
        if cmd:
            return cmd
    return None


def has_bg_shell(pid: int) -> bool:
    """Whether a Bash-tool shell still runs under claude. shortcut: a ps heuristic, since StopFailure carries no background_tasks."""
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,command="], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return True
    kids, cmds = defaultdict(list), {}
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            kids[int(parts[1])].append(int(parts[0]))
            cmds[int(parts[0])] = parts[2] if len(parts) > 2 else ""
    todo = list(kids[pid])
    while todo:
        p = todo.pop()
        if "shell-snapshots" in cmds[p]:
            return True
        todo += kids[p]
    return False


def settle(path: Optional[str]) -> None:
    """Wait until claude stops writing the transcript: unchanged for 0.2s, at most 2s."""
    if not path:
        return
    end = time.time() + 2
    last, since = None, time.time()
    while time.time() < end:
        try:
            size = os.path.getsize(path)
        except OSError:
            size = None
        if size != last:
            last, since = size, time.time()
        elif time.time() - since >= 0.2:
            return
        time.sleep(0.05)


class Supervisor:
    def __init__(self, cfg: Config, account: str, flags: list[str], prompt: Optional[str], dry_run: bool, manual: bool = False):
        self.cfg, self.flags, self.first_prompt, self.dry_run, self.manual = cfg, flags, prompt, dry_run, manual
        self.cwd = os.getcwd()
        self.pid = os.getpid()
        self.dir = store.run_dir(self.pid)
        self.offset = 0
        self.run = Run(account)
        self.child: Optional[subprocess.Popen] = None
        self.signal: Optional[int] = None
        self.published: Optional[dict] = None
        self.timeout = float(os.environ.get("AUTOSWITCH_HEALTH_TIMEOUT", "45"))
        self.tty = termios.tcgetattr(0) if termios and sys.stdin.isatty() else None

    def main(self) -> int:
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        store.atomic_write_json(self.dir / "settings.json", hook_settings())
        signal.signal(signal.SIGINT, signal.SIG_IGN)  # ^C belongs to claude
        signal.signal(signal.SIGQUIT, signal.SIG_IGN)
        for s in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, lambda sig, _: setattr(self, "signal", sig))
        try:
            self.launch(self.run.account, self.first_prompt, resume=None)
            while True:
                self.tick()
                time.sleep(0.1)
        except Exit as e:
            return e.code
        finally:
            shutil.rmtree(self.dir, ignore_errors=True)

    # -- process control -------------------------------------------------

    def launch(self, account: str, prompt: Optional[str], resume: Optional[str]) -> None:
        r = self.run
        r.gen += 1
        r.account = account
        diverged = link_shared(self.cfg, account)
        if diverged and r.gen == 1:
            print(f"autoswitch: {account} keeps its own {', '.join(diverged)} instead of the shared one in {self.cfg.base_config_dir}", file=sys.stderr)
        cfg_dir = self.cfg.account(account).config_dir
        env = claude_env(cfg_dir, {k: v for k, v in os.environ.items() if k != "AUTOSWITCH_ORIG_STATUSLINE"})
        env.update(
            AUTOSWITCH_RUN_DIR=str(self.dir),
            AUTOSWITCH_ACCOUNT=account,
            AUTOSWITCH_GEN=str(r.gen),
            # Without it, resuming a session another account started blocks the first message.
            CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG="1",
        )
        orig = orig_statusline(self.cwd, cfg_dir)
        if orig:
            env["AUTOSWITCH_ORIG_STATUSLINE"] = orig
        flags = claude_args.relaunch_flags(self.flags) if resume else self.flags
        cmd = ["claude", *flags, "--settings", str(self.dir / "settings.json")]
        cmd += ["--resume", resume] if resume else []
        cmd += [prompt] if prompt else []
        self.child = subprocess.Popen(cmd, env=env)

    def cut(self) -> None:
        child = self.child
        if child.poll() is None:
            settle(self.run.transcript_path)
            child.terminate()
            try:
                child.wait(10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if self.tty:
            termios.tcsetattr(0, termios.TCSANOW, self.tty)

    # -- event loop ------------------------------------------------------

    def tick(self) -> None:
        if self.signal:
            self.child.send_signal(self.signal)
            try:
                self.child.wait(10)
            except subprocess.TimeoutExpired:
                self.child.kill()
            raise Exit(128 + self.signal)
        child = self.child
        code = child.poll()
        for ev in self.read_events():
            if ev.get("gen") == self.run.gen:
                self.on_event(ev)
        self.poll_request()
        if code is not None and self.child is child:
            self.on_exit(code)
        r = self.run
        if r.phase is not Phase.RUNNING and time.time() > r.switch.deadline:
            self.fail(f"{r.account} did not take the session within {self.timeout:.0f}s")
        self.publish()

    def read_events(self) -> list[dict]:
        try:
            with open(self.dir / "events.jsonl", "rb") as f:
                f.seek(self.offset)
                data = f.read()
        except FileNotFoundError:
            return []
        end = data.rfind(b"\n") + 1  # a line still being written waits for the next tick
        self.offset += end
        out = []
        for line in data[:end].splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
        return out

    def on_event(self, ev: dict) -> None:
        r = self.run
        kind = ev["event"]
        if kind in TURN_EVENTS:
            r.last_turn = ev
        if r.phase is Phase.RUNNING:
            if kind == "SessionStart":
                r.session_id, r.transcript_path = ev["session_id"], ev["transcript_path"]
            elif kind == "Stop":
                self.evaluate()
            elif kind == "handoff":
                self.begin_switch(ev["target"], ev["prompt"], "prompt", (r.armed or {}).get("reason", ""))
            elif kind == "Notification" and ev.get("notification_type") == "idle_prompt" and r.armed:
                self.begin_switch(r.armed["target"], None, "idle", r.armed["reason"])
            elif kind == "StopFailure" and ev.get("error") in ACCOUNT_ERRORS:
                self.on_account_error(ev["error"])
            return
        s = r.switch
        if kind == "SessionStart" and ev["session_id"] == r.session_id:
            s.started = True
            r.transcript_path = ev["transcript_path"]
        if kind == "StopFailure" and ev.get("error") in ACCOUNT_ERRORS:
            self.fail(f"{r.account}: {ev['error']}")
        elif s.started and (s.prompt is None or (kind == "UserPromptSubmit" and not ev.get("blocked"))):
            self.journal("commit" if r.phase is Phase.PROBATION else "rolled_back", s)
            r.phase, r.switch = Phase.RUNNING, None

    def on_exit(self, code: int) -> None:
        r = self.run
        if r.phase is not Phase.RUNNING:
            self.fail(f"claude on {r.account} exited with {code}")
            return
        if r.session_id:
            print(f"autoswitch: resume with: asw -a {r.account} --resume {r.session_id}", file=sys.stderr)
        raise Exit(128 - code if code < 0 else code)

    def poll_request(self) -> None:
        path = self.dir / "request.json"
        if not path.exists():
            return
        try:
            req = read_json(path)
        except ValueError:
            req = None
        path.unlink(missing_ok=True)
        r = self.run
        if not req or req.get("target") == r.account or not self.cfg.account(req.get("target", "")):
            return
        r.request = req
        if r.phase is Phase.RUNNING and r.idle_safe:
            self.evaluate()

    # -- decisions -------------------------------------------------------

    def preflight(self, target: str) -> bool:
        if store.cooldown(target, time.time()):
            return False
        cfg_dir = self.cfg.account(target).config_dir
        if not (auth_status(cfg_dir) or {}).get("loggedIn"):
            return False
        if self.dry_run or (self.run.request or {}).get("dry_run"):
            return True  # a dry run reports the decision without touching the target's .claude.json
        try:
            mirror_ui_state(self.cfg.account(self.run.account).config_dir, cfg_dir, self.cwd)
        except (OSError, ValueError):
            return False
        return True

    def choose(self, forced_reason: Optional[str] = None) -> Optional[tuple[str, str]]:
        """(target, reason) that passed preflight, or None."""
        r = self.run
        if r.request and not forced_reason:
            target = r.request["target"]
            if self.preflight(target):
                return target, "manual request"
            r.request = None
            return None
        if self.manual:
            return None  # manual mode moves only on `asw to`
        now = time.time()
        usage = {n: store.read_usage(n) for n in self.cfg.names}
        unavailable: set[str] = set()
        while True:
            d = decide(r.account, self.cfg.names, usage, self.cfg.policy, now, frozenset(unavailable), forced_reason)
            if isinstance(d, Stay):
                return None
            if self.preflight(d.account):
                return d.account, d.reason
            unavailable.add(d.account)

    def evaluate(self) -> None:
        """At a Stop (or a request while idle): arm the switch, or disarm."""
        r = self.run
        choice = self.choose() if r.idle_safe and r.session_id else None
        if choice and (self.dry_run or (r.request or {}).get("dry_run")):
            self.dry_run_note(*choice, "stop")
            r.request = None
            choice = None
        self.set_armed({"target": choice[0], "reason": choice[1]} if choice else None)

    def on_account_error(self, error: str) -> None:
        r = self.run
        store.set_cooldown(r.account, time.time() + self.cfg.policy.cooldown_seconds, error)
        if not r.session_id or has_bg_shell(self.child.pid):
            return
        choice = self.choose(forced_reason=f"{r.account}: {error}")
        if not choice:
            return
        if self.dry_run:
            self.dry_run_note(*choice, "stop_failure")
            return
        self.begin_switch(choice[0], self.cfg.resume_prompt or None, "stop_failure", choice[1])

    def dry_run_note(self, target: str, reason: str, trigger: str) -> None:
        store.journal(run=self.pid, phase="dry_run", session_id=self.run.session_id, reason=reason, trigger=trigger, **{"from": self.run.account, "to": target})
        print(f"autoswitch (dry run): would move to {target}: {reason}", file=sys.stderr)

    # -- switching -------------------------------------------------------

    def begin_switch(self, target: str, prompt: Optional[str], trigger: str, reason: str) -> None:
        r = self.run
        r.switch = Switch(origin=r.account, target=target, reason=reason, trigger=trigger, prompt=prompt)
        self.journal("begin", r.switch)
        self.set_armed(None)
        r.request = None
        self.cut()
        self.relaunch(target, Phase.PROBATION)

    def relaunch(self, account: str, phase: Phase) -> None:
        r = self.run
        r.phase = phase
        r.switch.started = False
        r.switch.deadline = time.time() + self.timeout
        self.launch(account, r.switch.prompt, resume=r.session_id)

    def fail(self, why: str) -> None:
        r, s = self.run, self.run.switch
        self.cut()
        if r.phase is Phase.PROBATION:
            store.set_cooldown(s.target, time.time() + self.cfg.policy.cooldown_seconds, f"switch failed: {why}")
            self.journal("rollback", s, why)
            self.relaunch(s.origin, Phase.ROLLBACK)
            return
        self.journal("rollback_failed", s, why)
        d = self.cfg.account(s.origin).config_dir
        env = "env -u CLAUDE_CONFIG_DIR" if is_default(d) else f"CLAUDE_CONFIG_DIR={shlex.quote(d)}"
        print(f"autoswitch: could not bring the session back on {s.origin} ({why}). Resume it with:\n  {env} claude --resume {r.session_id}", file=sys.stderr)
        raise Exit(1)

    # -- published state -------------------------------------------------

    def journal(self, phase: str, s: Switch, reason: Optional[str] = None) -> None:
        store.journal(run=self.pid, phase=phase, session_id=self.run.session_id, reason=reason or s.reason, trigger=s.trigger, **{"from": s.origin, "to": s.target})

    def set_armed(self, armed: Optional[dict]) -> None:
        self.run.armed = armed
        if armed:
            store.atomic_write_json(self.dir / "armed.json", armed)
        else:
            (self.dir / "armed.json").unlink(missing_ok=True)

    def publish(self) -> None:
        r = self.run
        state = {"pid": self.pid, "account": r.account, "session_id": r.session_id, "phase": r.phase.value, "armed": r.armed, "cwd": self.cwd}
        if state != self.published:
            store.atomic_write_json(self.dir / "state.json", state)
            self.published = state


def run(account: Optional[str], dry_run: bool, manual: bool, argv: list[str]) -> int:
    if not shutil.which("claude"):
        print("autoswitch: `claude` is not on PATH.", file=sys.stderr)
        return 1
    if any(os.environ.get(v) for v in TOKEN_VARS):
        print(f"autoswitch: one of {', '.join(TOKEN_VARS)} is set, so every account would use it; running claude unsupervised.", file=sys.stderr)
        os.execvp("claude", ["claude", *argv])
    cfg = store.load_config()
    if not cfg.accounts:
        print("autoswitch: no accounts yet; run `asw add NAME` (usage: asw help).", file=sys.stderr)
        return 1
    if account and not cfg.account(account):
        print(f"autoswitch: unknown account {account!r}; known: {', '.join(cfg.names)}", file=sys.stderr)
        return 1
    flags, prompt, passthrough = claude_args.split(argv)
    name = account or pick_account(cfg, logged_in(cfg), time.time())
    if not name:
        print("autoswitch: no logged-in account is free; see `asw status`.", file=sys.stderr)
        return 1
    if passthrough:
        link_shared(cfg, name)
        os.execvpe("claude", ["claude", *argv], claude_env(cfg.account(name).config_dir))
    print(f"autoswitch: {'manual' if manual else 'auto'} mode on {name}", file=sys.stderr)
    return Supervisor(cfg, name, flags, prompt, dry_run, manual).main()
