<!-- README rule: say what the user can do, give a minimal example, and mention only caveats that change their decision.
     Mechanics and rationale go in docs/. When behavior changes, edit the existing text in all three languages instead of appending. -->

<h1 align="center">AutoSwitcher</h1>

<p align="center">
  <b>AutoSwitcher moves a Claude Code session between your subscription accounts before one runs out.</b>
</p>

<p align="center">
  <a href="#installation">Install</a> ·
  <a href="#usage">Usage</a> ·
  <a href="#auto-mode">Auto mode</a> ·
  <a href="#manual-mode">Manual mode</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#documentation">Docs</a>
</p>

<p align="center">
  <b>English</b> · <a href="README.zh-CN.md">简体中文</a> · <a href="README.ko.md">한국어</a>
</p>

---

Run `asw` instead of `claude`. When the account you are on nears its 5-hour or 7-day limit, `asw` waits until the current turn and its background tasks have finished. It then moves the same session to the account with the most room left and sends your next prompt there. If the new account can't take the session, you get the original account and session back. It works in any terminal, Orca included, and never edits your `settings.json`.

## Installation

```bash
uv tool install git+https://github.com/TeamOpenOrbit/AutoSwitcher
```

### Updating

```bash
uv tool upgrade autoswitcher
```

## Usage

### Add your accounts

```bash
asw add work
asw add personal
asw add spare
```

Each `add` opens a browser sign-in for that account. Sign in to a different account each time. A private window helps when the browser is already signed in to claude.ai. Do not change accounts with `/logout` inside Claude Code, because it can revoke the stored refresh token.

To use the account that plain `claude` is signed in to, register `~/.claude`. Any other config dir that is already signed in works the same way:

```bash
asw add main --config-dir ~/.claude
asw add work --config-dir /path/to/claude-config
```

### See every account

```bash
asw status
```

```text
ACCOUNT   LOGIN       5H %  5H RESET  7D %  7D RESET  DATA                    COOLDOWN  SESSIONS
work      max         93%   in 1h11m  61%   in 3d11h  2m ago (statusline)     -         4242
personal  max         0%    -         35%   in 5d18h  3h00m ago (statusline)  -         -
spare     logged out  -     -         -     -         -                       -         -

asw would start on: personal
```

### Auto mode

```bash
asw
```

This starts Claude Code on the account with the most room. The session moves when the account crosses 90% of its 5-hour window or 95% of its 7-day window. Claude options and a prompt go after `asw` unchanged:

```bash
asw --model opus "fix the failing test"
```

To use it in place of `claude`, add `alias claude='asw'` to your shell profile.

### Manual mode

```bash
asw -m
```

The session is handled the same way, but it never moves on its own. Move it with `asw to`.

### Move a running session

Inside the session, run it as a shell command with Claude Code's `!` prefix:

```text
!asw to personal
```

From another terminal, run `asw to personal`. When several sessions are running, add `--run PID` with the PID from the SESSIONS column of `asw status`. The session moves at your next prompt, and that prompt is sent on the new account. This works in both modes.

### Other commands

```bash
asw help                    # Usage guide in your language (English, 中文, 한국어)
asw -a work                 # Start on a given account
asw --dry-run               # Record what auto mode would do, change nothing
asw status --json           # Status for scripts
asw status --refresh        # Update idle accounts from the unofficial usage API
asw to work --dry-run       # Record the decision instead of moving
asw -- status               # Send a word that is also an asw command to claude as the prompt
```

`-p`/`--print` and Claude Code subcommands such as `asw mcp list` run `claude` directly on the account with the most room, without supervision.

## Tips

- **Does it interrupt running work?** No. A move is planned only when a turn ends with no background tasks. It then happens at your next prompt, after about 60 idle seconds, or right after a turn that failed on a usage limit.
- **Is my prompt lost when the session moves?** No. The prompt that starts the move is blocked on the old account and sent again on the new one. Only text moves. Pasted images do not.
- **Slash commands** such as `/clear` run on the current account. The move waits for the next plain prompt.
- **Hitting a limit in the middle of a turn** ends that turn with an error. `asw` moves at once and sends `continue` on the new account. Change that text with `resume_prompt` in the config.
- **"This session belongs to another account"**: `asw` sets `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG=1` for the sessions it starts. If the dialog still blocks the prompt, the move counts as failed and the session goes back to the original account.
- **Does an idle account show too little usage?** `asw` reads an account's usage only while running on it. If you used that account elsewhere, such as on claude.ai or another machine, run `asw status --refresh`.
- **Orca agent tabs** start `claude` themselves, so `asw` can't supervise them. Run `asw` in an Orca terminal.
- **Is `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN` set?** Every account would use it, so `asw` runs `claude` without supervision. Unset it to rotate accounts.

## How it works

- Each account is its own `CLAUDE_CONFIG_DIR`, the multi-account setup that Claude Code's docs describe. Each has its own sign-in, so a move writes no credentials and leaves other running sessions alone. The plain `claude` sign-in in `~/.claude` runs with `CLAUDE_CONFIG_DIR` unset, because Claude Code reads it only then.
- Session history is shared. `projects/`, `history.jsonl`, `todos/` and similar entries in each account dir are symlinks into `~/.claude`, so `claude --resume <id>` finds the same transcript under any account.
- Usage comes from the `rate_limits` field that Claude Code sends to the status line. Your own status line still runs and looks the same. An idle account's window counts as empty once its reset time has passed.
- Hooks and the status line are passed with `claude --settings` for that run only.
- To move, `asw` stops `claude` with SIGTERM and starts it on the new account with `--resume <id> <prompt>`. The move is kept only when the new process reports the same session and accepts the prompt. Otherwise the original account is started the same way, and the failed account rests for 30 minutes.
- Before a move, folder trust and onboarding are copied into the new account's `.claude.json`, after a backup, so it doesn't stop at a dialog.

## Data locations

| Path | Contents |
|---|---|
| `~/.autoswitcher/config.json` | Accounts, thresholds, `resume_prompt`, `base_config_dir` |
| `~/.autoswitcher/accounts/<name>/` | The `CLAUDE_CONFIG_DIR` that `asw add` made for an account |
| `~/.autoswitcher/usage/<name>.json` | Last usage reading of an account |
| `~/.autoswitcher/cooldown/<name>.json` | When a failed or exhausted account can be used again |
| `~/.autoswitcher/journal.jsonl` | Every move: begin, commit, rollback, rolled_back |
| `~/.autoswitcher/runs/<pid>/` | State of a running `asw` session |

Set `AUTOSWITCH_HOME` to put these somewhere else. Tokens are never written to these files or to any log. Sign-ins stay where Claude Code keeps them: the macOS Keychain, or `.credentials.json` in the account dir on Linux.

## Advanced

### Configuration

`asw add` maintains the account list in `~/.autoswitcher/config.json`. Edit the other keys by hand:

```json
{
  "policy": {"five_hour": 90, "seven_day": 95, "cooldown_seconds": 1800},
  "resume_prompt": "continue",
  "base_config_dir": "~/.claude"
}
```

`base_config_dir` is the config dir whose history every account shares.

### JSON output

`asw status --json` prints `{"accounts": [...], "next": NAME}`. Each account has `five_hour` and `seven_day` with `used_percentage` and `resets_at` in epoch seconds, plus `logged_in`, `plan`, `observed_at`, `source`, `cooldown` and `sessions`.

### Check the installed Claude Code

From a clone of this repository:

```bash
uv run python scripts/check_real_claude.py
```

It runs the real `claude` with throwaway, signed-out config dirs, so it uses no account and no usage. It checks the five Claude Code behaviors that `asw` depends on. Run it again after you update Claude Code.

To try a real move between two of your accounts:

```bash
uv run python scripts/e2e_two_accounts.py ~/.claude /path/to/other-config
```

It moves a session from the first account to the second, then makes a move fail and checks that the session comes back. This spends four short haiku turns.

## Documentation

- [docs/design.md](docs/design.md) explains why accounts are separate config dirs, why a move waits for the next prompt instead of happening at the Stop hook, how a failed move is rolled back, what was taken from claude-swap, cux and ccdaddy, and the known limits. Read it to find out why `asw` did or didn't move a session.

`asw help` prints the usage guide. `asw <command> -h` lists the flags of a command.

## Uninstall

```bash
uv tool uninstall autoswitcher
rm -rf ~/.autoswitcher
```

Your sessions stay in `~/.claude/projects`. On macOS, the sign-ins of the account dirs stay in the Keychain as `Claude Code-credentials-<8 hex digits>` until you delete them in Keychain Access.

## Requirements

- macOS or Linux
- Python 3.10+ and [uv](https://docs.astral.sh/uv/)
- Claude Code with `background_tasks` in the Stop hook input (tested on 2.1.346)

## Contributing

```bash
uv run pytest
```

The tests drive `tests/fake_claude.py` in place of the real binary, so they need no account. [docs/design.md](docs/design.md#tests) lists the scenarios they replay.

## License

MIT
