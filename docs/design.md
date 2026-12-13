# Design

**English** · [简体中文](design.zh-CN.md) · [한국어](design.ko.md)

This page explains why `asw` works the way it does. For what it does and how to use it, see the [README](../README.md).

## What was taken from existing tools

[claude-swap](https://github.com/realiti4/claude-swap), [cux](https://github.com/inulute/cux) and [ccdaddy](https://github.com/Kweiza/ccdaddy) were analyzed first. By default all three swap the one global sign-in in place: the Keychain item and `oauthAccount` in `.claude.json`. Every other session on the machine then changes account too, in the middle of its work. Since Claude Code 2.1.333, an open session stops at "This session belongs to another account". That breaks the rule that running work is never interrupted, so none of them is a dependency. Their designs and verified facts are reused instead.

| Taken | From |
| --- | --- |
| Hooks write events to a per-supervisor file that the supervisor polls. Hooks do nothing outside a supervised run | cux |
| Dropping session flags when relaunching. Waiting for transcript writes to stop before cutting | cux |
| Per-window thresholds, a cooldown, and treating an idle account's window as empty after its reset time | claude-swap, ccdaddy |
| The Keychain service name per `CLAUDE_CONFIG_DIR`: `Claude Code-credentials-` plus the first 8 hex digits of the path's SHA-256 | claude-swap, ccdaddy. Checked against two Orca profiles on a real machine |
| The unofficial `/api/oauth/usage` request (`anthropic-beta: oauth-2025-04-20`) and its budget of about 30 requests per hour | claude-swap, cux, ccdaddy |
| Linking `projects/` from each account's `CLAUDE_CONFIG_DIR` to one shared place | claude-swap session mode, Orca |

What is new is the safe boundary and the rollback. None of the three checks `background_tasks`, and none of them returns to the original account and session when a switch fails.

## Accounts are separate config dirs, not swapped credentials

Each account has its own `CLAUDE_CONFIG_DIR`. Claude Code's [environment variable reference](https://code.claude.com/docs/en/env-vars) describes this as the way to run several accounts side by side. Each dir gets its own Keychain item, so a switch writes no credentials at all. Other sessions are unaffected, refresh tokens never race, and there is no credential state to roll back.

The plain `claude` sign-in is the exception. Claude Code reads it from the unsuffixed Keychain item `Claude Code-credentials` and from `~/.claude.json` only while `CLAUDE_CONFIG_DIR` is unset. With the variable set to `~/.claude`, it looks for a suffixed item and reports "not logged in" (checked on 2.1.346). So an account whose config dir is `~/.claude` runs with the variable unset, and its trust and onboarding are read from and written to `~/.claude.json`.

The obstacle is session history. Changing `CLAUDE_CONFIG_DIR` splits history into `<config>/projects/`, and `--resume <id>` can't find a session under another account. So the dirs that `asw add` makes link `projects/`, `history.jsonl`, `todos/`, `file-history/` and similar entries into `base_config_dir` (default `~/.claude`). Every account reads and writes the same transcripts, so any account resumes the same session ID. Orca solves the same problem the same way: each of its account profiles links `projects/` to `~/.claude/projects`.

`.claude.json` stays per account because it holds `oauthAccount`. Right before a switch, the folder trust (`hasTrustDialogAccepted`) and the onboarding flag that the current account already has are copied into the target account. Without them the target would show the trust dialog, run no hooks, and the switch would count as failed. The file is backed up first and written to a temp file that is then renamed into place.

ccdaddy splits only the credential store with `CLAUDE_SECURESTORAGE_CONFIG_DIR`. That variable is not in the official docs, so it is not used.

## Usage comes from the status line; the unofficial API sits in one adapter

The [status line](https://code.claude.com/docs/en/statusline) receives `rate_limits.five_hour` and `rate_limits.seven_day` with `used_percentage` and `resets_at` in epoch seconds. This is the official source, but it covers only the account of that session. An idle account is judged by its last reading and its reset times. A window whose reset time has passed counts as 0%. Usage from other machines or claude.ai stays invisible this way.

`asw status --refresh` fills that gap with the unofficial `GET /api/oauth/usage`. Only `src/autoswitcher/usage_api.py` knows about it. It reads the account's access token and never refreshes it. An expired token leaves the old reading in place. If the endpoint changes, only that file changes.

## A switch is planned at Stop and carried out at the next boundary

The Stop hook alone can't prove the turn is over. Another plugin's Stop hook can return `decision: "block"` and make Claude keep going, and our hook can't see that result. So Stop only decides and plans. The cut happens at a signal from Claude Code that a turn has definitely ended:

- `UserPromptSubmit` runs after the previous turn ends and before the next one starts. A prompt that this hook blocks is not processed.
- `idle_prompt` arrives only after about 60 seconds without input and with no background agent running.
- `StopFailure` runs instead of Stop when an API error ends the turn, and it can't make the turn continue.

Background work is checked with [`background_tasks` in the Stop input](https://code.claude.com/docs/en/hooks#stop-input). A non-empty array means a shell, subagent, monitor or similar task is still running, so no switch is planned. A missing field can't prove anything, so no switch is planned either. The `StopFailure` input has no such field, so there `ps` is used to look for a shell that the Bash tool started under `claude`.

Resuming a session that another account started makes Claude Code block the first message with "This session belongs to another account". The supervisor sets `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG=1` for its `claude`. The variable is not in the official docs; it was found in the 2.1.345 binary. A test with two signed-in accounts on 2.1.346 showed what it changes: without it, the dialog blocks the handed-over prompt and no `UserPromptSubmit` runs. If a later version drops it, the prompt is not accepted, and the switch is rolled back.

Manual mode (`asw -m`) runs the same machinery but plans a switch only for an `asw to` request.

## A failed switch is rolled back

A switch follows this state machine:

```text
RUNNING --boundary--> PROBATION(new account) --SessionStart(same id) + prompt accepted--> RUNNING(new account)
                      PROBATION --exit, timeout, account error--> ROLLBACK(original account)
                      ROLLBACK --SessionStart(same id) + prompt accepted--> RUNNING(original account)
                      ROLLBACK --failure--> exit and print the manual resume command
```

The handed-over prompt goes along on the rollback too, so it is never lost. A failed account is left out for `cooldown_seconds`. During a switch, the only state that changes is the supervisor's memory and the journal. Credentials and other sessions are never touched, which leaves one session to restore.

## State files

| Path under `~/.autoswitcher` | Written by |
| --- | --- |
| `config.json` | `asw add` |
| `usage/<account>.json` | the status line of sessions on that account |
| `cooldown/<account>.json` | the supervisor |
| `runs/<pid>/events.jsonl` | hooks run by that supervisor's `claude` |
| `runs/<pid>/armed.json`, `state.json`, `settings.json` | that supervisor |
| `runs/<pid>/request.json` | `asw to`. The supervisor deletes it after reading |
| `journal.jsonl` | the supervisor. Append only |

Each file has one writer, so nothing needs a lock. JSON files are written to a temp file and renamed into place. No token is written to any file or log.

## Tests

The tests use no real account and no usage. `tests/fake_claude.py` stands in for `claude`. It runs the hooks and status line passed with `--settings`, resumes from the transcript in the shared `projects/`, and exits on SIGTERM.

```bash
uv run pytest
```

`tests/test_scenarios.py` and `tests/test_cli.py` replay these scenarios:

- A limit nears during work, the switch waits for the boundary, and the session resumes: usage reaches 92% mid-turn, but nothing is cut before the tool finishes. The next prompt moves to another account, which reads the earlier conversation of the same session.
- No switch is planned while a background task runs.
- A failed switch is recovered: when the new account dies at start or never sends `SessionStart`, the original account resumes the same session with the same prompt. The credential files stay byte-for-byte the same.
- When the new account opens the session but never accepts the handed-over prompt, as when "This session belongs to another account" blocks the first message, the switch is rolled back at the end of the probation.
- A target account that is signed out is never cut over to.
- `idle_prompt` moves the session without a prompt. A `rate_limit` in `StopFailure` moves it at once and sends `resume_prompt`.
- `asw to` moves an idle session at the next prompt.
- Manual mode never moves on its own, even over the threshold, but follows `asw to`.
- `--dry-run` only records the decision and leaves the target's `.claude.json` alone.
- The plain `claude` sign-in in `~/.claude` works as an account: it runs without `CLAUDE_CONFIG_DIR`, and trust moves in and out of `~/.claude.json`.

`scripts/check_real_claude.py` checks the real `claude` binary with throwaway, signed-out config dirs, so it uses no account and no usage:

```bash
uv run python scripts/check_real_claude.py
```

It checks that hooks passed with `--settings` run, that `UserPromptSubmit` blocks and hands over a prompt when a switch is planned, that SIGTERM ends `claude`, that another config dir sharing `projects/` resumes the same session ID, and that without the shared `projects/` the resume fails and `claude` exits. All five pass on Claude Code 2.1.346.

`scripts/e2e_two_accounts.py` makes two real moves with two signed-in accounts. It spends four short haiku turns:

```bash
uv run python scripts/e2e_two_accounts.py ~/.claude /path/to/other-config
```

First, a turn on the first account, `asw to b`, and the next prompt runs on the second account in the same session. Then the same again through a `claude` shim that drops `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG`: the dialog appears, and the session returns to the first account with the same prompt. Both pass on Claude Code 2.1.346, with the plain `claude` sign-in as the first account.

## Known limits

- Usage is read only while `asw` runs on an account. If an idle account was used elsewhere, its numbers look low until `asw status --refresh`.
- Only the text of a handed-over prompt moves. Pasted images do not.
- The background shell check after `StopFailure` is a guess from the process list, because that hook input has no official field for it.
- When another program starts `claude` itself, as Orca agent tabs do, `asw` can't supervise it.
- `settings.json` in a dir made by `asw add` is a link to the one in `base_config_dir`. If Claude Code replaces the link with a regular file, that account's settings drift apart. `asw` never overwrites a real file.
- With `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN` set, every account would use that token, so `asw` runs `claude` without supervision.
- A move at `idle_prompt` and a move right after a `rate_limit` error were not tried with real accounts, because that needs a real limit to run out. The fake `claude` covers both.
- How Claude Code merges a `--settings` that you pass yourself with the one from `asw` is unchecked.
- A handed-over prompt that starts with `-` or equals a subcommand name such as `doctor` may be read by `claude` as an option or a subcommand when it relaunches.
- If another `claude` runs on the target account, its write to the target's `.claude.json` and ours can collide, and one change can be lost. `.claude.json.autoswitch-backup` is kept before every write.
- Only macOS and Linux are supported.
