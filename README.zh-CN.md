<!-- README 规则：只写用户能做什么、最小的示例，以及会改变用户选择的注意事项。
     原理和理由放在 docs/。行为改变时，修改三种语言中已有的文字，不要追加。 -->

<h1 align="center">AutoSwitcher</h1>

<p align="center">
  <b>AutoSwitcher 在某个 Claude Code 订阅账号用尽之前，把会话移到另一个账号上。</b>
</p>

<p align="center">
  <a href="#安装">安装</a> ·
  <a href="#用法">用法</a> ·
  <a href="#自动模式">自动模式</a> ·
  <a href="#手动模式">手动模式</a> ·
  <a href="#工作原理">工作原理</a> ·
  <a href="#文档">文档</a>
</p>

<p align="center">
  <a href="README.md">English</a> · <b>简体中文</b> · <a href="README.ko.md">한국어</a>
</p>

---

用 `asw` 代替 `claude` 运行。当前账号的 5 小时或 7 天用量接近上限时，`asw` 会等当前轮次和后台任务结束，然后把同一个会话移到剩余额度最多的账号，并在那个账号上发送你的下一条提示。如果新账号接不住这个会话，你会回到原来的账号和会话。它在任何终端里都能用，包括 Orca，并且不会修改你的 `settings.json`。

## 安装

```bash
uv tool install git+https://github.com/TeamOpenOrbit/AutoSwitcher
```

### 更新

```bash
uv tool upgrade autoswitcher
```

## 用法

### 添加账号

```bash
asw add work
asw add personal
asw add spare
```

每次 `add` 都会为该账号打开浏览器登录页。每次请登录不同的账号。如果浏览器已经登录了 claude.ai，用隐私窗口更方便。不要在 Claude Code 里用 `/logout` 切换账号，它可能会吊销已保存的 refresh token。

要使用直接运行 `claude` 时登录的账号，注册 `~/.claude`。其他已经登录过的配置目录也用同样的方式注册：

```bash
asw add main --config-dir ~/.claude
asw add work --config-dir /path/to/claude-config
```

### 查看所有账号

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

### 自动模式

```bash
asw
```

在剩余额度最多的账号上启动 Claude Code。当该账号超过 5 小时窗口的 90% 或 7 天窗口的 95% 时，会话会被移走。Claude 的选项和提示原样写在 `asw` 后面：

```bash
asw --model opus "修复失败的测试"
```

要用它代替 `claude`，在 shell 配置文件里加上 `alias claude='asw'`。

### 手动模式

```bash
asw -m
```

会话的处理方式相同，但不会自己移动。用 `asw to` 移动。

### 移动正在运行的会话

在会话里，用 Claude Code 的 `!` 前缀运行 shell 命令：

```text
!asw to personal
```

在另一个终端里运行 `asw to personal`。如果有多个会话在运行，加上 `--run PID`，PID 取自 `asw status` 的 SESSIONS 列。会话在你的下一条提示时移动，那条提示会在新账号上发送。两种模式都适用。

### 其他命令

```bash
asw help                    # 使用说明（按系统语言显示 English、中文或한국어）
asw -a work                 # 在指定账号上启动
asw --dry-run               # 只记录自动模式会做什么，不做任何改动
asw status --json           # 供脚本使用的状态输出
asw status --refresh        # 用非官方用量 API 更新空闲账号
asw to work --dry-run       # 只记录决定，不移动
asw -- status               # 把与 asw 命令同名的词作为提示发给 claude
```

`-p`/`--print` 以及 `asw mcp list` 这类 Claude Code 子命令，会在剩余额度最多的账号上直接运行 `claude`，不受监管。

## 提示

- **会打断正在进行的工作吗？** 不会。只有当一轮结束且没有后台任务时，才会计划切换。真正的切换发生在你发送下一条提示时、约 60 秒无输入后，或者某一轮已经因用量上限报错结束时。
- **移动会话时提示会丢吗？** 不会。触发移动的那条提示在旧账号上被拦下，在新账号上重新发送。只有文字会被带过去，粘贴的图片不会。
- **`/clear` 之类的斜杠命令**在当前账号上执行。移动会等到下一条普通提示。
- **一轮进行到一半时撞到上限**，这一轮会以错误结束。`asw` 会立即移动，并在新账号上发送 `continue`。这段文字可以用配置里的 `resume_prompt` 修改。
- **"This session belongs to another account"**：`asw` 会为它启动的会话设置 `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG=1`。如果这个对话框仍然拦下了提示，这次移动就算失败，会话会回到原来的账号。
- **空闲账号的用量显示偏低？** `asw` 只在某个账号上运行时才读取它的用量。如果你在别处用过这个账号，比如 claude.ai 或另一台机器，运行 `asw status --refresh`。
- **Orca 的 agent 标签页**会自己启动 `claude`，所以 `asw` 无法监管它们。请在 Orca 的终端里运行 `asw`。
- **设置了 `CLAUDE_CODE_OAUTH_TOKEN`、`ANTHROPIC_API_KEY` 或 `ANTHROPIC_AUTH_TOKEN`？** 每个账号都会用到它，所以 `asw` 会不加监管地运行 `claude`。要轮换账号，请取消设置。

## 工作原理

- 每个账号有自己的 `CLAUDE_CONFIG_DIR`，这是 Claude Code 文档里介绍的多账号并用方式。每个账号各自登录，所以切换时不写任何凭据，也不影响其他正在运行的会话。`~/.claude` 中的默认登录在不设置 `CLAUDE_CONFIG_DIR` 的情况下运行，因为 Claude Code 只在这时读取它。
- 会话记录是共享的。每个账号目录里的 `projects/`、`history.jsonl`、`todos/` 等条目都是指向 `~/.claude` 的符号链接，所以在任何账号下，`claude --resume <id>` 都能找到同一份 transcript。
- 用量来自 Claude Code 发给状态栏的 `rate_limits` 字段。你原来的状态栏照常运行，显示也不变。空闲账号的窗口在重置时间过后按 0% 计算。
- hooks 和状态栏通过 `claude --settings` 只注入到这一次运行。
- 移动时，`asw` 用 SIGTERM 结束 `claude`，再在新账号上用 `--resume <id> <提示>` 启动它。只有当新进程报告了同一个会话并接受了提示，这次移动才算成功。否则用同样的方式启动原来的账号，失败的账号休息 30 分钟。
- 移动之前，会先备份，再把文件夹信任和引导完成状态复制到新账号的 `.claude.json`，这样新账号不会停在对话框上。

## 数据位置

| 路径 | 内容 |
|---|---|
| `~/.autoswitcher/config.json` | 账号列表、阈值、`resume_prompt`、`base_config_dir` |
| `~/.autoswitcher/accounts/<名称>/` | `asw add` 为每个账号创建的 `CLAUDE_CONFIG_DIR` |
| `~/.autoswitcher/usage/<名称>.json` | 账号最近一次的用量 |
| `~/.autoswitcher/cooldown/<名称>.json` | 失败或用尽的账号何时可以再用 |
| `~/.autoswitcher/journal.jsonl` | 每次移动的记录：begin、commit、rollback、rolled_back |
| `~/.autoswitcher/runs/<pid>/` | 正在运行的 `asw` 会话的状态 |

设置 `AUTOSWITCH_HOME` 可以换到别的位置。令牌不会写入这些文件，也不会写入任何日志。登录信息留在 Claude Code 存放它们的地方：macOS 上是钥匙串，Linux 上是账号目录里的 `.credentials.json`。

## 高级

### 配置

账号列表由 `asw add` 维护在 `~/.autoswitcher/config.json` 里。其他键手动修改：

```json
{
  "policy": {"five_hour": 90, "seven_day": 95, "cooldown_seconds": 1800},
  "resume_prompt": "continue",
  "base_config_dir": "~/.claude"
}
```

`base_config_dir` 是所有账号共享记录的配置目录。

### JSON 输出

`asw status --json` 输出 `{"accounts": [...], "next": 名称}`。每个账号有 `five_hour` 和 `seven_day`，各含 `used_percentage` 和以 epoch 秒表示的 `resets_at`，另外还有 `logged_in`、`plan`、`observed_at`、`source`、`cooldown` 和 `sessions`。

### 检查已安装的 Claude Code

在本仓库的克隆目录里运行：

```bash
uv run python scripts/check_real_claude.py
```

它用未登录的临时配置目录运行真实的 `claude`，所以不使用任何账号，也不消耗用量。它检查 `asw` 依赖的五项 Claude Code 行为。更新 Claude Code 后请再运行一次。

要用你自己的两个账号试一次真实的移动：

```bash
uv run python scripts/e2e_two_accounts.py ~/.claude /path/to/other-config
```

它把会话从第一个账号移到第二个账号，然后让一次移动失败，并检查会话是否回到原处。这会消耗四次简短的 haiku 轮次。

## 文档

- [docs/design.zh-CN.md](docs/design.zh-CN.md) 说明为什么每个账号用单独的配置目录、为什么移动发生在下一条提示而不是 Stop hook、失败的移动如何回滚、从 claude-swap、cux 和 ccdaddy 借鉴了什么，以及已知的限制。想知道 `asw` 为什么移动或没有移动会话时，请读它。

`asw help` 输出使用说明。`asw <命令> -h` 列出该命令的选项。

## 卸载

```bash
uv tool uninstall autoswitcher
rm -rf ~/.autoswitcher
```

你的会话保留在 `~/.claude/projects`。在 macOS 上，账号目录的登录信息以 `Claude Code-credentials-<8 位十六进制>` 的名字留在钥匙串里，需要时在“钥匙串访问”中删除。

## 要求

- macOS 或 Linux
- Python 3.10 及以上，以及 [uv](https://docs.astral.sh/uv/)
- Stop hook 输入中带有 `background_tasks` 的 Claude Code（在 2.1.346 上验证）

## 参与贡献

```bash
uv run pytest
```

测试使用 `tests/fake_claude.py` 代替真实程序，因此不需要账号。测试重放的场景列在 [docs/design.zh-CN.md](docs/design.zh-CN.md#测试) 中。

## 许可证

MIT
