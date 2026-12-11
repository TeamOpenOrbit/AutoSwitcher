"""Entrypoints claude runs through `--settings`. They only record; the supervisor decides.

A broken hook must never break claude, so every path exits 0.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from autoswitcher.domain import parse_rate_limits
from autoswitcher.store import append_jsonl, read_json, write_usage

# Copied from claude's hook input into the event when present.
FIELDS = {"SessionStart": "source", "StopFailure": "error", "Notification": "notification_type"}


def hook(event: str) -> int:
    run = os.environ.get("AUTOSWITCH_RUN_DIR")
    if not run:
        return 0
    try:
        data = json.load(sys.stdin)
        ev = {
            "gen": int(os.environ.get("AUTOSWITCH_GEN", "0")),
            "event": event,
            "session_id": data.get("session_id"),
            "transcript_path": data.get("transcript_path"),
        }
        if event in FIELDS:
            ev[FIELDS[event]] = data.get(FIELDS[event])
        if event == "Stop":
            ev["background_tasks"] = data.get("background_tasks")  # None: claude could not say, so not safe
        block = None
        if event == "UserPromptSubmit":
            prompt = data.get("prompt") or ""
            armed = read_json(Path(run) / "armed.json")
            # Slash commands (/exit, /clear...) run where they are; the next plain prompt carries the switch.
            if armed and not prompt.lstrip().startswith("/"):
                ev.update(event="handoff", target=armed["target"], prompt=prompt)
                block = {
                    "decision": "block",
                    "reason": f"autoswitch: moving this session to {armed['target']}; your prompt will be re-sent there.",
                    "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "suppressOriginalPrompt": True},
                }
            else:
                ev["blocked"] = False
        # Record before blocking: a blocked prompt the supervisor never hears about would be lost.
        append_jsonl(Path(run) / "events.jsonl", ev)
        if block:
            print(json.dumps(block))
    except Exception:
        pass
    return 0


def statusline() -> int:
    if not os.environ.get("AUTOSWITCH_RUN_DIR"):
        return 0
    raw = sys.stdin.read()
    try:
        usage = parse_rate_limits(json.loads(raw), int(time.time()))
        if usage:
            write_usage(os.environ["AUTOSWITCH_ACCOUNT"], usage)
    except Exception:
        pass
    orig = os.environ.get("AUTOSWITCH_ORIG_STATUSLINE")
    if orig:
        try:
            r = subprocess.run(["sh", "-c", orig], input=raw, capture_output=True, text=True, timeout=5)
            sys.stdout.write(r.stdout)
        except Exception:
            pass
    return 0
