"""Stand-in for `claude` in scenario tests; installed as an executable named `claude`.

Behaviour comes from the JSON file at FAKE_CLAUDE_SCENARIO, keyed by account (the basename
of CLAUDE_CONFIG_DIR). Every observable action is appended to FAKE_CLAUDE_LOG.
It runs the hooks and statusline it gets through --settings, the way claude does.
"""

import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

# Like claude: without CLAUDE_CONFIG_DIR it uses ~/.claude, ~/.claude.json and the plain sign-in.
# Setting CLAUDE_CONFIG_DIR, even to ~/.claude, switches to a per-path Keychain item that holds no sign-in.
EXPLICIT = os.environ.get("CLAUDE_CONFIG_DIR")
CFG = EXPLICIT or os.path.expanduser("~/.claude")
GLOBAL = Path(CFG) / ".claude.json" if EXPLICIT else Path.home() / ".claude.json"
ACCOUNT = os.path.basename(CFG.rstrip("/")) if EXPLICIT else "default"
with open(os.environ["FAKE_CLAUDE_SCENARIO"]) as f:
    SCEN = json.load(f).get(ACCOUNT, {})


def log(action, **kw):
    line = json.dumps({"account": ACCOUNT, "pid": os.getpid(), "t": time.time(), "action": action, **kw}) + "\n"
    fd = os.open(os.environ["FAKE_CLAUDE_LOG"], os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    os.write(fd, line.encode())
    os.close(fd)


def leave(code):
    log("exit", code=code)
    sys.exit(code)


def auth(args):
    logged_in = SCEN.get("logged_in", True) and not (EXPLICIT and os.path.realpath(EXPLICIT) == os.path.realpath(os.path.expanduser("~/.claude")))
    if args[:1] == ["status"]:
        print(json.dumps({"loggedIn": logged_in, "email": f"{ACCOUNT}@example.com", "subscriptionType": "max" if logged_in else None, "configDirectory": CFG}))
        sys.exit(0 if logged_in else 1)
    log("auth", args=args)
    sys.exit(0)


def readline():
    # Byte at a time, so a killed process never swallows input meant for its successor.
    buf = b""
    while (c := os.read(0, 1)) != b"\n":
        if not c:
            return None
        buf += c
    return buf.decode()


def main():
    args = sys.argv[1:]
    if args[:1] == ["auth"]:
        auth(args[1:])
    settings, resume, prompt, i = {}, None, None, 0
    while i < len(args):
        a = args[i]
        if a == "--settings":
            settings = json.loads(Path(args[i + 1]).read_text())
            i += 2
        elif a in ("--resume", "-r"):
            resume = args[i + 1]
            i += 2
        else:
            if not a.startswith("-"):
                prompt = a
            i += 1

    signal.signal(signal.SIGTERM, lambda *_: (log("sigterm"), sys.exit(143)))
    log("start", argv=args)
    if SCEN.get("fail") == "exit_on_start":
        leave(1)

    cwd = os.getcwd()
    project = Path(CFG) / "projects" / re.sub(r"[^A-Za-z0-9]", "-", cwd)
    if resume:
        transcript = project / f"{resume}.jsonl"
        if not transcript.exists():
            print("No conversation found", file=sys.stderr)
            leave(1)
        sid = resume
        log("resume", session_id=sid, context_lines=len(transcript.read_text().splitlines()))
    else:
        sid = str(uuid.uuid4())
        project.mkdir(parents=True, exist_ok=True)
        transcript = project / f"{sid}.jsonl"
        transcript.touch()
        log("new_session", session_id=sid)

    try:
        projects = json.loads(GLOBAL.read_text()).get("projects", {})
    except (OSError, ValueError):
        projects = {}
    if not any(v.get("hasTrustDialogAccepted") for k, v in projects.items() if Path(cwd).is_relative_to(k)):
        log("trust_dialog")  # real claude waits on the dialog and runs no hooks
        while True:
            time.sleep(1)

    def run_hooks(event, notification_type=None, **payload):
        if notification_type:
            payload["notification_type"] = notification_type
        outs = []
        for group in settings.get("hooks", {}).get(event, []):
            if notification_type and group.get("matcher") not in (None, "", notification_type):
                continue
            for h in group["hooks"]:
                data = {"session_id": sid, "transcript_path": str(transcript), "cwd": cwd, "hook_event_name": event, **payload}
                r = subprocess.run(["sh", "-c", h["command"]], input=json.dumps(data), capture_output=True, text=True)
                outs.append(r.stdout)
        return outs

    def append(role, text):
        with open(transcript, "a") as f:
            f.write(json.dumps({"type": role, "text": text}) + "\n")

    turns = SCEN.get("turns") or [{}]
    turn_no = 0

    def process(prompt):
        nonlocal turn_no
        outs = run_hooks("UserPromptSubmit", prompt=prompt)
        if any(json.loads(o).get("decision") == "block" for o in outs if o.strip()):
            log("blocked", prompt=prompt)
            return
        turn = turns[min(turn_no, len(turns) - 1)]
        log("prompt", prompt=prompt, turn=turn_no)
        turn_no += 1
        append("user", prompt)
        statusline = settings.get("statusLine", {}).get("command")
        if statusline and turn.get("rate_limits"):
            subprocess.run(["sh", "-c", statusline], input=json.dumps({"session_id": sid, "rate_limits": turn["rate_limits"]}), capture_output=True, text=True)
        log("tool_start")
        time.sleep(turn.get("tool_seconds", 0))
        log("tool_done")
        append("assistant", f"done: {prompt}")
        if turn.get("stop_failure"):
            log("stop_failure", error=turn["stop_failure"])
            run_hooks("StopFailure", error=turn["stop_failure"])
        else:
            log("stop", background_tasks=turn.get("background_tasks", []))
            run_hooks("Stop", stop_hook_active=False, background_tasks=turn.get("background_tasks", []))

    if SCEN.get("fail") == "no_session_start":
        log("idle_without_session_start")
        while True:
            time.sleep(1)
    run_hooks("SessionStart", source="resume" if resume else "startup")
    log("session_start", session_id=sid)
    if prompt and SCEN.get("fail") == "drop_prompt":
        # Like claude's "This session belongs to another account, so nothing was sent."
        log("dropped", prompt=prompt)
    elif prompt:
        process(prompt)
    while (line := readline()) is not None:
        if line == "/exit":
            leave(0)
        if line == "/idle":
            log("idle_prompt")
            run_hooks("Notification", notification_type="idle_prompt", message="Claude is waiting for your input")
        elif line:
            process(line)
    leave(0)


main()
