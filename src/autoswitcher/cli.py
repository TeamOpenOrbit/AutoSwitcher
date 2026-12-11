from __future__ import annotations

import argparse
import sys

from autoswitcher import hooks


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    p = argparse.ArgumentParser(prog="autoswitch", description="Rotate Claude Code subscription accounts at safe turn boundaries.")
    sub = p.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("hook", help="internal: run by claude for a hook event")
    h.add_argument("event")
    sub.add_parser("statusline", help="internal: run by claude as the status line")
    a = p.parse_args(argv)
    if a.cmd == "hook":
        return hooks.hook(a.event)
    return hooks.statusline()
