# 设计

[English](design.md) · **简体中文** · [한국어](design.ko.md)

本文说明 `asw` 为什么这样工作。它做什么、怎么用，请看 [README](../README.zh-CN.md)。

## 从现有工具借鉴了什么

我们先分析了 [claude-swap](https://github.com/realiti4/claude-swap)、[cux](https://github.com/inulute/cux) 和 [ccdaddy](https://github.com/Kweiza/ccdaddy)。这三个工具默认都是原地替换唯一的全局登录，也就是钥匙串条目和 `.claude.json` 里的 `oauthAccount`。这样一来，机器上其他正在运行的会话也会在工作途中换了账号。从 Claude Code 2.1.333 起，已打开的会话会停在 "This session belongs to another account"。这违背了“绝不打断正在运行的工作”这一原则，所以三者都没有作为依赖使用，而是借鉴了它们的设计和已验证的事实。

| 借鉴的内容 | 来源 |
| --- | --- |
| hooks 把事件写进每个监管进程自己的文件，监管进程轮询该文件。监管之外 hooks 什么都不做 | cux |
| 重新启动时去掉与会话有关的参数。切断前等待 transcript 停止写入 | cux |
| 按窗口设阈值、冷却时间，以及空闲账号的窗口在重置时间过后按空计算 | claude-swap、ccdaddy |
| 每个 `CLAUDE_CONFIG_DIR` 对应的钥匙串服务名：`Claude Code-credentials-` 加路径 SHA-256 的前 8 位十六进制 | claude-swap、ccdaddy。在一台真实机器上的两个 Orca 配置上核对过 |
| 非官方 `/api/oauth/usage` 的请求格式（`anthropic-beta: oauth-2025-04-20`）以及每小时约 30 次的额度 | claude-swap、cux、ccdaddy |
| 把每个账号 `CLAUDE_CONFIG_DIR` 里的 `projects/` 链接到同一个共享位置 | claude-swap 会话模式、Orca |

新做的部分是安全的切换时机和回滚。这三个工具都不检查 `background_tasks`，切换失败时也都不会回到原来的账号和会话。

## 账号是独立的配置目录，而不是替换凭据

每个账号有自己的 `CLAUDE_CONFIG_DIR`。Claude Code 的[环境变量参考](https://code.claude.com/docs/en/env-vars)把它介绍为并排使用多个账号的方式。每个目录有自己的钥匙串条目，所以切换时完全不写凭据。其他会话不受影响，refresh token 不会互相竞争，也没有需要回滚的凭据状态。

直接运行 `claude` 时的默认登录是个例外。只有在没有设置 `CLAUDE_CONFIG_DIR` 时，Claude Code 才会从不带后缀的钥匙串条目 `Claude Code-credentials` 和 `~/.claude.json` 读取它。把这个变量设为 `~/.claude` 时，它会去找带后缀的条目，并报告“未登录”（在 2.1.346 上核对过）。所以配置目录为 `~/.claude` 的账号在不设置该变量的情况下运行，它的信任和引导状态从 `~/.claude.json` 读取并写回那里。

难点是会话记录。改变 `CLAUDE_CONFIG_DIR` 会把记录分散到各自的 `<config>/projects/`，在另一个账号下 `--resume <id>` 就找不到会话。所以 `asw add` 创建的目录会把 `projects/`、`history.jsonl`、`todos/`、`file-history/` 等条目链接到 `base_config_dir`（默认 `~/.claude`）。所有账号读写同一批 transcript，因此任何账号都能恢复同一个会话 ID。Orca 也用同样的办法解决同一个问题：它的每个账号配置都把 `projects/` 链接到 `~/.claude/projects`。

`.claude.json` 按账号分开，因为里面有 `oauthAccount`。切换之前，会把当前账号已经接受的文件夹信任（`hasTrustDialogAccepted`）和引导完成标记复制到目标账号。没有它们，目标账号会弹出信任对话框、不运行 hooks，这次切换就会被判为失败。写入前先备份，先写临时文件再重命名到位。

ccdaddy 用 `CLAUDE_SECURESTORAGE_CONFIG_DIR` 只拆分凭据存储。这个变量不在官方文档里，所以没有采用。

## 用量来自状态栏，非官方 API 隔离在一个适配器里

[状态栏](https://code.claude.com/docs/en/statusline)会收到 `rate_limits.five_hour` 和 `rate_limits.seven_day`，其中有 `used_percentage` 和以 epoch 秒表示的 `resets_at`。这是官方来源，但只包含该会话所用账号的数据。空闲账号按最后一次读数和重置时间判断，重置时间已过的窗口按 0% 计算。在其他机器或 claude.ai 上的用量用这种方式看不到。

`asw status --refresh` 用非官方的 `GET /api/oauth/usage` 补上这个空缺。只有 `src/autoswitcher/usage_api.py` 知道这个接口。它只读取账号的 access token，从不刷新。令牌过期时保留旧读数。如果接口变了，只需要改这一个文件。

## 在 Stop 时计划切换，在下一个边界执行

单靠 Stop hook 无法证明这一轮已经结束。其他插件的 Stop hook 可以返回 `decision: "block"` 让 Claude 继续，而我们的 hook 看不到这个结果。所以 Stop 只负责判断和计划，真正切断发生在 Claude Code 明确表示一轮已经结束的信号上：

- `UserPromptSubmit` 在上一轮结束之后、下一轮开始之前运行。被这个 hook 拦下的提示不会被处理。
- `idle_prompt` 只在约 60 秒无输入、且没有后台 agent 运行时才会出现。
- `StopFailure` 在 API 错误结束一轮时代替 Stop 运行，并且无法让这一轮继续。

后台工作通过 [Stop 输入中的 `background_tasks`](https://code.claude.com/docs/en/hooks#stop-input) 检查。数组非空表示还有 shell、subagent、monitor 之类的任务在运行，此时不计划切换。字段缺失时无法证明任何事，同样不计划切换。`StopFailure` 的输入没有这个字段，所以那时用 `ps` 查看 `claude` 下面是否还有 Bash 工具启动的 shell。

恢复由另一个账号开始的会话时，Claude Code 会用 "This session belongs to another account" 拦下第一条消息。监管进程会给它启动的 `claude` 设置 `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG=1`。这个变量不在官方文档里，是在 2.1.345 的程序中找到的。在 2.1.346 上用两个已登录账号测试的结果是：没有它，对话框会拦下转交的提示，`UserPromptSubmit` 也不会运行。如果以后的版本去掉了它，提示不会被接受，这次切换会被回滚。

手动模式（`asw -m`）使用同一套机制，但只在有 `asw to` 请求时才计划切换。

## 失败的切换会被回滚

切换遵循下面的状态机：

```text
RUNNING --边界--> PROBATION(新账号) --SessionStart(同一 id) + 接受提示--> RUNNING(新账号)
                  PROBATION --退出、超时、账号错误--> ROLLBACK(原账号)
                  ROLLBACK --SessionStart(同一 id) + 接受提示--> RUNNING(原账号)
                  ROLLBACK --失败--> 退出并打印手动恢复命令
```

转交的提示在回滚时也会一起带上，所以不会丢失。失败的账号在 `cooldown_seconds` 内不参与选择。切换期间唯一变化的状态是监管进程的内存和日志。凭据和其他会话从不触碰，需要恢复的只剩一个会话。

## 状态文件

| `~/.autoswitcher` 下的路径 | 写入者 |
| --- | --- |
| `config.json` | `asw add` |
| `usage/<账号>.json` | 在该账号上运行的会话的状态栏 |
| `cooldown/<账号>.json` | 监管进程 |
| `runs/<pid>/events.jsonl` | 该监管进程的 `claude` 运行的 hooks |
| `runs/<pid>/armed.json`、`state.json`、`settings.json` | 该监管进程 |
| `runs/<pid>/request.json` | `asw to`。监管进程读取后删除 |
| `journal.jsonl` | 监管进程，只追加 |

每个文件只有一个写入者，所以不需要锁。JSON 文件先写临时文件再重命名到位。任何文件和日志里都不写令牌。

## 测试

测试不使用真实账号，也不消耗用量。`tests/fake_claude.py` 代替 `claude`：它运行通过 `--settings` 传入的 hooks 和状态栏，从共享 `projects/` 里的 transcript 恢复会话，收到 SIGTERM 时退出。

```bash
uv run pytest
```

`tests/test_scenarios.py` 和 `tests/test_cli.py` 重放这些场景：

- 工作中接近上限，切换等到边界，会话恢复：用量在一轮中途达到 92%，但工具执行完之前不会切断。下一条提示时移到另一个账号，新账号读到同一会话之前的对话。
- 后台任务运行时不计划切换。
- 切换失败后恢复：新账号一启动就退出，或者一直不发 `SessionStart` 时，原账号以同一个会话和同一条提示恢复。凭据文件逐字节保持不变。
- 新账号打开了会话却一直不接受转交的提示（例如 "This session belongs to another account" 拦下第一条消息）时，在观察期结束时回滚。
- 目标账号未登录时，绝不切过去。
- `idle_prompt` 会在不带提示的情况下移动会话。`StopFailure` 中的 `rate_limit` 会立即移动并发送 `resume_prompt`。
- `asw to` 会在下一条提示时移动空闲的会话。
- 手动模式即使超过阈值也不会自己移动，但会跟随 `asw to`。
- `--dry-run` 只记录决定，不碰目标账号的 `.claude.json`。
- `~/.claude` 中的默认登录也能作为账号使用：它在不设置 `CLAUDE_CONFIG_DIR` 的情况下运行，信任状态写入并读取自 `~/.claude.json`。

`scripts/check_real_claude.py` 用未登录的临时配置目录检查真实的 `claude` 程序，不使用账号，也不消耗用量：

```bash
uv run python scripts/check_real_claude.py
```

它检查：通过 `--settings` 传入的 hooks 会运行；计划切换时 `UserPromptSubmit` 会拦下并转交提示；SIGTERM 能结束 `claude`；共享 `projects/` 的另一个配置目录能恢复同一个会话 ID；不共享 `projects/` 时恢复失败且 `claude` 退出。五项在 Claude Code 2.1.346 上全部通过。

`scripts/e2e_two_accounts.py` 用两个已登录的账号做两次真实的移动，会消耗四次简短的 haiku 轮次：

```bash
uv run python scripts/e2e_two_accounts.py ~/.claude /path/to/other-config
```

第一次：在第一个账号上进行一轮，执行 `asw to b`，下一条提示在同一个会话里于第二个账号上运行。第二次：通过一个去掉 `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG` 的 `claude` 替身再做一遍，这时对话框出现，会话带着同一条提示回到第一个账号。以 `~/.claude` 的默认登录作为第一个账号，两项在 Claude Code 2.1.346 上都通过了。

## 已知限制

- 只有 `asw` 在某个账号上运行时才读取它的用量。空闲账号如果在别处用过，在运行 `asw status --refresh` 之前数字会偏低。
- 转交的提示只带文字，粘贴的图片不会带过去。
- `StopFailure` 之后对后台 shell 的检查是根据进程列表的推测，因为该 hook 输入没有对应的官方字段。
- 当别的程序自己启动 `claude` 时（例如 Orca 的 agent 标签页），`asw` 无法监管。
- `asw add` 创建的目录里的 `settings.json` 是指向 `base_config_dir` 中那个文件的链接。如果 Claude Code 把链接替换成普通文件，该账号的设置就会和其他账号分开。`asw` 从不覆盖真实文件。
- 设置了 `CLAUDE_CODE_OAUTH_TOKEN`、`ANTHROPIC_API_KEY` 或 `ANTHROPIC_AUTH_TOKEN` 时，每个账号都会用那个令牌，所以 `asw` 会不加监管地运行 `claude`。
- 在 `idle_prompt` 时的移动，以及 `rate_limit` 错误之后立即进行的移动，没有用真实账号试过，因为那需要真的用完额度。这两种情况都由假的 `claude` 覆盖。
- 你自己传入的 `--settings` 与 `asw` 的 `--settings` 如何合并，尚未验证。
- 如果转交的提示以 `-` 开头，或与 `doctor` 这类子命令同名，重新启动时 `claude` 可能把它当成选项或子命令。
- 如果目标账号上还运行着另一个 `claude`，它和 `asw` 同时写目标的 `.claude.json` 时，可能丢失其中一方的改动。每次写入前都会保留 `.claude.json.autoswitch-backup`。
- 只支持 macOS 和 Linux。
