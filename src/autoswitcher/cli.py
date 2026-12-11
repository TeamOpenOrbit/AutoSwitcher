from __future__ import annotations

import argparse
import dataclasses
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from autoswitcher import hooks, store, supervisor, usage_api
from autoswitcher.accounts import auth_status
from autoswitcher.domain import WINDOWS, Usage

RUN_USAGE = "autoswitch run [--account NAME] [--dry-run] [claude args...]"


def split_run_args(argv: list[str]) -> tuple[Optional[str], bool, list[str]]:
    """Our options come first; everything from the first token we don't own goes to claude."""
    account, dry_run, i = None, False, 0
    while i < len(argv):
        t = argv[i]
        if t == "--dry-run":
            dry_run = True
        elif t == "--account" and i + 1 < len(argv):
            account = argv[i + 1]
            i += 1
        elif t.startswith("--account="):
            account = t.split("=", 1)[1]
        else:
            break
        i += 1
    return account, dry_run, argv[i:]


def dur(seconds: float) -> str:
    s = max(int(seconds), 0)
    if s >= 86400:
        return f"{s // 86400}d{s % 86400 // 3600}h"
    if s >= 3600:
        return f"{s // 3600}h{s % 3600 // 60:02d}m"
    return f"{s // 60}m" if s >= 60 else f"{s}s"


def status(as_json: bool, refresh: bool) -> int:
    cfg = store.load_config()
    runs = store.live_runs()
    sessions = {n: [pid for pid, st in runs.items() if st.get("account") == n] for n in cfg.names}
    auth = {a.name: auth_status(a.config_dir) or {} for a in cfg.accounts}
    if refresh:
        # Only idle accounts: a running session's statusline is fresher and costs no API budget.
        for a in cfg.accounts:
            if auth[a.name].get("loggedIn") and not sessions[a.name]:
                got = usage_api.fetch(a.config_dir)
                if isinstance(got, Usage):
                    store.write_usage(a.name, got)
                else:
                    print(f"autoswitch: {a.name}: usage refresh failed: {got}", file=sys.stderr)
    now = time.time()
    rows = []
    for a in cfg.accounts:
        u = store.read_usage(a.name)
        row = {
            "account": a.name,
            "logged_in": bool(auth[a.name].get("loggedIn")),
            "plan": auth[a.name].get("subscriptionType"),
            "observed_at": u.observed_at if u else None,
            "source": u.source if u else None,
            "cooldown": store.cooldown(a.name, now),
            "sessions": sessions[a.name],
        }
        for w in WINDOWS:
            win = getattr(u, w) if u else None
            row[w] = {"used_percentage": win.used_at(now), "resets_at": win.resets_at} if win else None
        rows.append(row)
    pick = supervisor.pick_account(cfg, {n for n, s in auth.items() if s.get("loggedIn")}, now)
    if as_json:
        print(json.dumps({"accounts": rows, "next": pick}, indent=1))
        return 0
    if not rows:
        print("No accounts yet. Add one with: autoswitch add NAME")
        return 0

    def window(w):
        if not w:
            return ["-", "-"]
        left = w["resets_at"] - now
        return [f"{w['used_percentage']:.0f}%", f"in {dur(left)}" if left > 0 else "-"]

    table = [["ACCOUNT", "LOGIN", "5H %", "5H RESET", "7D %", "7D RESET", "DATA", "COOLDOWN", "SESSIONS"]]
    for r in rows:
        table.append([
            r["account"],
            (r["plan"] or "yes") if r["logged_in"] else "logged out",
            *window(r["five_hour"]),
            *window(r["seven_day"]),
            f"{dur(now - r['observed_at'])} ago ({r['source']})" if r["observed_at"] else "-",
            f"{dur(r['cooldown']['until'] - now)} left" if r["cooldown"] else "-",
            ",".join(map(str, r["sessions"])) or "-",
        ])
    widths = [max(len(row[i]) for row in table) for i in range(len(table[0]))]
    for row in table:
        print("  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip())
    print(f"\nautoswitch run would start on: {pick or 'none (no logged-in account is free)'}")
    return 0


def switch(name: str, run_pid: Optional[int], dry_run: bool) -> int:
    cfg = store.load_config()
    acct = cfg.account(name)
    if not acct:
        print(f"autoswitch: unknown account {name!r}; known: {', '.join(cfg.names) or 'none'}", file=sys.stderr)
        return 1
    here = os.environ.get("AUTOSWITCH_RUN_DIR")
    runs = store.live_runs()
    if run_pid is not None:
        if run_pid not in runs:
            print(f"autoswitch: no running session with pid {run_pid}", file=sys.stderr)
            return 1
        target = store.run_dir(run_pid)
    elif here:
        target = Path(here)
    elif len(runs) == 1:
        target = store.run_dir(next(iter(runs)))
    else:
        print("autoswitch: no running `autoswitch run` session." if not runs else f"autoswitch: several sessions are running ({', '.join(map(str, runs))}); pass --run PID.", file=sys.stderr)
        return 1
    if not (auth_status(acct.config_dir) or {}).get("loggedIn"):
        print(f"autoswitch: {name} is not logged in; run `autoswitch add {name}`.", file=sys.stderr)
        return 1
    cd = store.cooldown(name, time.time())
    if cd:
        print(f"autoswitch: {name} is cooling down for {dur(cd['until'] - time.time())} ({cd['reason']}).", file=sys.stderr)
        return 1
    store.atomic_write_json(target / "request.json", {"target": name, "dry_run": dry_run})
    print(f"autoswitch: {'dry run: will record' if dry_run else 'will move'} the session to {name} at its next safe boundary.")
    return 0


def add(name: str, config_dir: Optional[str]) -> int:
    if not store.NAME_RE.match(name):
        print("autoswitch: account names may use letters, digits, '.', '_' and '-'.", file=sys.stderr)
        return 1
    cfg = store.load_config()
    d = os.path.abspath(os.path.expanduser(config_dir)) if config_dir else str(store.home() / "accounts" / name)
    cfg = dataclasses.replace(cfg, accounts=(*(a for a in cfg.accounts if a.name != name), store.Account(name, d)))
    Path(d).mkdir(mode=0o700, parents=True, exist_ok=True)
    store.save_config(cfg)
    supervisor.link_shared(cfg, name)
    if not (auth_status(d) or {}).get("loggedIn"):
        subprocess.run(["claude", "auth", "login"], env={**os.environ, "CLAUDE_CONFIG_DIR": d})
    st = auth_status(d) or {}
    print(f"autoswitch: {name} uses {d} ({(st.get('subscriptionType') or 'logged in') if st.get('loggedIn') else 'not logged in'}).")
    return 0 if st.get("loggedIn") else 1


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv[:1] == ["run"]:
            return supervisor.run(*split_run_args(argv[1:]))
        return dispatch(argv)
    except store.ConfigError as e:
        print(f"autoswitch: {e}", file=sys.stderr)
        return 1


def dispatch(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="autoswitch", description="Rotate Claude Code subscription accounts at safe turn boundaries.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status", help="show every account's login, usage, cooldown and sessions")
    s.add_argument("--json", action="store_true")
    s.add_argument("--refresh", action="store_true", help="refresh idle accounts from the unofficial usage API")
    sub.add_parser("run", help="run claude, switching accounts at safe boundaries", usage=RUN_USAGE)
    w = sub.add_parser("switch", help="move a running session to NAME at its next safe boundary")
    w.add_argument("name")
    w.add_argument("--run", type=int, metavar="PID", help="which `autoswitch run` (see status)")
    w.add_argument("--dry-run", action="store_true")
    a = sub.add_parser("add", help="register an account (logs in when needed)")
    a.add_argument("name")
    a.add_argument("--config-dir", metavar="PATH", help="an existing claude config dir to use as is")
    h = sub.add_parser("hook", help="internal: run by claude for a hook event")
    h.add_argument("event")
    sub.add_parser("statusline", help="internal: run by claude as the status line")
    args = p.parse_args(argv)
    if args.cmd == "status":
        return status(args.json, args.refresh)
    if args.cmd == "switch":
        return switch(args.name, args.run, args.dry_run)
    if args.cmd == "add":
        return add(args.name, args.config_dir)
    if args.cmd == "hook":
        return hooks.hook(args.event)
    return hooks.statusline()
