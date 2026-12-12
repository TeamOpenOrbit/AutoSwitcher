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
from autoswitcher.domain import WINDOWS, Policy, Usage

SUBCOMMANDS = ("status", "to", "add", "hook", "statusline")
HELP_FLAGS = ("help", "-h", "--help")


GUIDES = {
    "en": """asw: move a Claude Code session between your accounts as their usage fills up.

Once
  asw add work              Add an account. A sign-in page opens. Once per account
  asw status                5-hour and 7-day usage, reset times and sign-in of every account

Run (instead of claude)
  asw                       Auto mode. Moves to another account past {five}% of 5 hours or {seven}% of 7 days
  asw -m                    Manual mode. Never moves on its own, only on asw to
  asw -a work               Start on the work account
  asw --model opus "fix it" Claude options and a prompt go after it unchanged

Move a running session (both modes)
  !asw to work              Inside the session. From the next prompt on, it runs on work
  asw to work               From another terminal. With several sessions, add --run PID (SESSIONS column of asw status)

Good to know
  - Running work is never cut. The move happens at your next prompt, which is sent again on the new account
  - If the new account can't take the session, you get the original account and session back
  - asw --dry-run only records whether it would move. Log: {journal}
  - To use it in place of claude: alias claude='asw'
""",
    "zh": """asw：随着用量增长，在你的账号之间移动 Claude Code 会话。

首次
  asw add work              添加账号。会打开登录页面。每个账号一次
  asw status                每个账号的 5 小时、7 天用量，重置时间和登录状态

运行（代替 claude）
  asw                       自动模式。超过 5 小时 {five}% 或 7 天 {seven}% 时移到其他账号
  asw -m                    手动模式。不会自己移动，只在 asw to 时移动
  asw -a work               在 work 账号上启动
  asw --model opus "修复"    Claude 的选项和提示原样写在后面

移动正在运行的会话（两种模式都适用）
  !asw to work              在会话里。从下一条提示起在 work 上运行
  asw to work               在另一个终端里。有多个会话时加 --run PID（asw status 的 SESSIONS 列）

须知
  - 不会切断正在进行的工作。移动发生在你的下一条提示时，该提示会在新账号上重新发送
  - 新账号接不住会话时，会回到原来的账号和会话
  - asw --dry-run 只记录是否会移动。日志：{journal}
  - 要代替 claude 使用：alias claude='asw'
""",
    "ko": """asw: Claude Code 계정을 사용량에 따라 바꿔 가며 같은 세션을 이어 씁니다.

처음 한 번
  asw add work              계정 등록. 로그인 창이 열립니다. 계정마다 한 번씩
  asw status                계정별 5시간·7일 사용량, 리셋 시각, 로그인 상태

실행 (claude 대신)
  asw                       자동 모드. 5시간 {five}% 또는 7일 {seven}%를 넘으면 다른 계정으로 옮깁니다
  asw -m                    수동 모드. 스스로 옮기지 않고 asw to로만 옮깁니다
  asw -a work               work 계정으로 시작
  asw --model opus "질문"    claude 옵션과 프롬프트는 뒤에 그대로 붙입니다

실행 중인 세션 옮기기 (두 모드 모두)
  !asw to work              세션 안에서. 다음 프롬프트부터 work 계정
  asw to work               다른 터미널에서. 세션이 여럿이면 --run PID (asw status의 SESSIONS 열)

알아 둘 것
  - 작업 도중에는 끊지 않습니다. 다음 프롬프트를 보낼 때 옮기고 그 프롬프트를 새 계정에서 다시 보냅니다
  - 새 계정이 세션을 이어받지 못하면 원래 계정과 세션으로 되돌립니다
  - asw --dry-run은 옮길지 판단만 기록합니다. 기록: {journal}
  - claude 대신 쓰려면: alias claude='asw'
""",
}


def guide() -> str:
    try:
        p = store.load_config().policy
    except store.ConfigError:
        p = Policy()
    # The first set locale variable wins, as in gettext.
    loc = next((os.environ[v] for v in ("LC_ALL", "LC_MESSAGES", "LANG") if os.environ.get(v)), "")
    text = GUIDES.get(loc[:2].lower(), GUIDES["en"])
    return text.format(five=f"{p.five_hour:.0f}", seven=f"{p.seven_day:.0f}", journal=store.home() / "journal.jsonl")


def split_run_args(argv: list[str]) -> tuple[Optional[str], bool, bool, list[str]]:
    """Our options come first; everything from the first token we don't own (or after `--`) goes to claude."""
    account, dry_run, manual, i = None, False, False, 0
    while i < len(argv):
        t = argv[i]
        if t == "--":
            i += 1
            break
        if t == "--dry-run":
            dry_run = True
        elif t in ("-m", "--manual"):
            manual = True
        elif t in ("-a", "--account") and i + 1 < len(argv):
            account = argv[i + 1]
            i += 1
        elif t.startswith("--account="):
            account = t.split("=", 1)[1]
        else:
            break
        i += 1
    return account, dry_run, manual, argv[i:]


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
        print("No accounts yet. Add one with: asw add NAME  (usage: asw help)")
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
    print(f"\nasw would start on: {pick or 'none (no logged-in account is free)'}")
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
        print("autoswitch: no running `asw` session." if not runs else f"autoswitch: several sessions are running ({', '.join(map(str, runs))}); pass --run PID.", file=sys.stderr)
        return 1
    if not (auth_status(acct.config_dir) or {}).get("loggedIn"):
        print(f"autoswitch: {name} is not logged in; run `asw add {name}`.", file=sys.stderr)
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
        if argv[:1] and argv[0] in HELP_FLAGS:
            print(guide(), end="")
            return 0
        if argv[:1] and argv[0] in SUBCOMMANDS:
            return dispatch(argv)
        return supervisor.run(*split_run_args(argv))
    except store.ConfigError as e:
        print(f"autoswitch: {e}", file=sys.stderr)
        return 1


def dispatch(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="asw", description="Rotate Claude Code subscription accounts at safe turn boundaries. See `asw help`.")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status", help="show every account's login, usage, cooldown and sessions")
    s.add_argument("--json", action="store_true")
    s.add_argument("--refresh", action="store_true", help="refresh idle accounts from the unofficial usage API")
    w = sub.add_parser("to", help="move a running session to NAME at its next safe boundary")
    w.add_argument("name")
    w.add_argument("--run", type=int, metavar="PID", help="which `asw` session (see the SESSIONS column of status)")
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
    if args.cmd == "to":
        return switch(args.name, args.run, args.dry_run)
    if args.cmd == "add":
        return add(args.name, args.config_dir)
    if args.cmd == "hook":
        return hooks.hook(args.event)
    return hooks.statusline()
