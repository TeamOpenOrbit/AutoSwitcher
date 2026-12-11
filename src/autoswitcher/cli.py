from __future__ import annotations

import argparse
import sys

from autoswitcher import hooks, supervisor

RUN_USAGE = "autoswitch run [--account NAME] [--dry-run] [claude args...]"


def split_run_args(argv: list[str]) -> tuple[str | None, bool, list[str]]:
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


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["run"]:
        return supervisor.run(*split_run_args(argv[1:]))
    p = argparse.ArgumentParser(prog="autoswitch", description="Rotate Claude Code subscription accounts at safe turn boundaries.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="run claude under supervision", usage=RUN_USAGE)
    h = sub.add_parser("hook", help="internal: run by claude for a hook event")
    h.add_argument("event")
    sub.add_parser("statusline", help="internal: run by claude as the status line")
    a = p.parse_args(argv)
    if a.cmd == "hook":
        return hooks.hook(a.event)
    return hooks.statusline()
