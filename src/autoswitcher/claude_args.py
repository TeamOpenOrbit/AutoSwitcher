"""Split `claude` argv the way its commander parser does, from `claude --help` (2.1.345)."""

from __future__ import annotations

from typing import Iterator, Optional

# `<x>` in --help: takes exactly one value.
ONE = {
    "--agent", "--agents", "--append-system-prompt", "--autocompact", "--debug-file", "--effort",
    "--environment", "--fallback-model", "--input-format", "--json-schema", "--max-budget-usd",
    "--model", "-n", "--name", "--output-format", "--permission-mode", "--permission-prompts",
    "--plugin-dir", "--plugin-url", "--remote-control-session-name-prefix", "--session-id",
    "--setting-sources", "--settings", "--system-prompt", "--system-prompt-snapshot",
    # Named in --help prose but not listed as options.
    "--system-prompt-file", "--append-system-prompt-file", "--permission-prompt-tool",
}
# `<x...>`: consumes every following token that does not start with '-'.
VARIADIC = {
    "--add-dir", "--allowed-tools", "--allowedTools", "--betas", "--disallowed-tools",
    "--disallowedTools", "--file", "--mcp-config", "--tools",
}
# `[x]`: consumes the next token only if it does not start with '-'.
OPTIONAL = {
    "--cloud", "-d", "--debug", "--from-pr", "--prompt-suggestions", "--remote-control",
    "-r", "--resume", "--teleport", "-w", "--worktree",
}
COMMANDS = {
    "accept-program", "agents", "attach", "auth", "auto-mode", "doctor", "gateway", "import",
    "install", "logs", "mcp", "plugin", "plugins", "purge", "respawn", "rm", "setup-token",
    "stop", "kill", "ultrareview", "update", "upgrade",
}
# claude answers these and exits, so there is no session to supervise.
ONE_SHOT = {"-p", "--print", "-v", "--version", "-h", "--help"}
# A relaunch resumes the tracked session itself, so these would pick a different one.
SESSION_PICKERS = {"-c", "--continue", "-r", "--resume", "--session-id", "--fork-session", "--from-pr"}


def _scan(argv: list[str]) -> Iterator[tuple[Optional[str], list[str]]]:
    """Yield (option name, its tokens) per option, and (None, [token]) per positional."""
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            for rest in argv[i + 1 :]:
                yield None, [rest]
            return
        if not tok.startswith("-") or tok == "-":
            yield None, [tok]
            i += 1
            continue
        name = tok.split("=", 1)[0] if tok.startswith("--") else tok
        j = i + 1
        if "=" not in tok:
            if name in ONE and j < len(argv):
                j += 1
            elif name in VARIADIC:
                while j < len(argv) and not argv[j].startswith("-"):
                    j += 1
            elif name in OPTIONAL and j < len(argv) and not argv[j].startswith("-"):
                j += 1
        yield name, argv[i:j]
        i = j


def split(argv: list[str]) -> tuple[list[str], Optional[str], bool]:
    """(flags, prompt, passthrough). passthrough: -p, --version, --help or a subcommand, so nothing to supervise."""
    flags: list[str] = []
    prompt = None
    passthrough = False
    for name, toks in _scan(argv):
        if name is None and prompt is None and not passthrough:
            if toks[0] in COMMANDS:
                passthrough = True
            else:
                prompt = toks[0]
            continue
        passthrough = passthrough or name in ONE_SHOT
        flags += toks
    return flags, prompt, passthrough


def relaunch_flags(flags: list[str]) -> list[str]:
    return [t for name, toks in _scan(flags) if name not in SESSION_PICKERS for t in toks]
