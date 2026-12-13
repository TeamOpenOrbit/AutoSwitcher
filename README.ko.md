<!-- README 규칙: 사용자가 할 수 있는 일과 최소한의 예시, 선택을 바꾸는 주의점만 적습니다.
     동작 원리와 이유는 docs/에 둡니다. 동작이 바뀌면 덧붙이지 말고 세 언어의 기존 문장을 고칩니다. -->

<h1 align="center">AutoSwitcher</h1>

<p align="center">
  <b>AutoSwitcher는 Claude Code 구독 계정 하나가 바닥나기 전에 세션을 다른 계정으로 옮겨 줍니다.</b>
</p>

<p align="center">
  <a href="#설치">설치</a> ·
  <a href="#사용법">사용법</a> ·
  <a href="#자동-모드">자동 모드</a> ·
  <a href="#수동-모드">수동 모드</a> ·
  <a href="#동작-방식">동작 방식</a> ·
  <a href="#문서">문서</a>
</p>

<p align="center">
  <a href="README.md">English</a> · <a href="README.zh-CN.md">简体中文</a> · <b>한국어</b>
</p>

---

`claude` 대신 `asw`를 실행하세요. 지금 계정의 5시간 또는 7일 사용량이 한도에 가까워지면, `asw`는 진행 중인 턴과 백그라운드 작업이 끝날 때까지 기다립니다. 그다음 같은 세션을 가장 여유 있는 계정으로 옮기고, 다음 프롬프트를 그 계정에서 보냅니다. 새 계정이 세션을 이어받지 못하면 원래 계정과 세션으로 돌아갑니다. Orca를 포함한 어느 터미널에서나 동작하고, `settings.json`은 고치지 않습니다.

## 설치

```bash
uv tool install git+https://github.com/TeamOpenOrbit/AutoSwitcher
```

### 업데이트

```bash
uv tool upgrade autoswitcher
```

## 사용법

### 계정 등록

```bash
asw add work
asw add personal
asw add spare
```

`add`를 실행할 때마다 그 계정의 브라우저 로그인 창이 열립니다. 매번 다른 계정으로 로그인하세요. 브라우저가 이미 claude.ai에 로그인되어 있으면 시크릿 창을 쓰는 편이 쉽습니다. Claude Code 안에서 `/logout`으로 계정을 바꾸지 마세요. 저장된 refresh token이 폐기될 수 있습니다.

그냥 `claude`로 로그인해 쓰던 계정은 `~/.claude`로 등록합니다. 이미 로그인된 다른 설정 디렉터리도 같은 방법으로 등록합니다.

```bash
asw add main --config-dir ~/.claude
asw add work --config-dir /path/to/claude-config
```

### 모든 계정 확인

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

### 자동 모드

```bash
asw
```

가장 여유 있는 계정으로 Claude Code를 시작합니다. 그 계정이 5시간 창의 90% 또는 7일 창의 95%를 넘으면 세션을 옮깁니다. Claude 옵션과 프롬프트는 `asw` 뒤에 그대로 붙입니다.

```bash
asw --model opus "실패하는 테스트 고쳐 줘"
```

`claude` 대신 쓰려면 셸 설정 파일에 `alias claude='asw'`를 넣으세요.

### 수동 모드

```bash
asw -m
```

세션은 똑같이 다루지만 스스로 옮기지 않습니다. `asw to`로 옮깁니다.

### 실행 중인 세션 옮기기

세션 안에서는 Claude Code의 `!` 접두사로 셸 명령을 실행합니다.

```text
!asw to personal
```

다른 터미널에서는 `asw to personal`을 실행합니다. 세션이 여러 개 돌고 있으면 `asw status`의 SESSIONS 열에 있는 PID로 `--run PID`를 붙입니다. 세션은 다음 프롬프트에서 옮겨지고, 그 프롬프트는 새 계정에서 보내집니다. 두 모드 모두에서 동작합니다.

### 그 밖의 명령

```bash
asw help                    # 사용법 안내 (시스템 언어에 따라 English, 中文, 한국어)
asw -a work                 # 지정한 계정으로 시작
asw --dry-run               # 자동 모드가 할 일을 기록만 하고 아무것도 바꾸지 않음
asw status --json           # 스크립트용 상태 출력
asw status --refresh        # 쉬고 있는 계정의 사용량을 비공식 API로 갱신
asw to work --dry-run       # 옮기지 않고 판단만 기록
asw -- status               # asw 명령과 이름이 같은 단어를 claude 프롬프트로 보냄
```

`-p`/`--print`나 `asw mcp list` 같은 Claude Code 하위 명령은 감독 없이 가장 여유 있는 계정에서 `claude`를 바로 실행합니다.

## 팁

- **진행 중인 작업이 끊기나요?** 아니요. 턴이 백그라운드 작업 없이 끝났을 때만 전환을 예약합니다. 실제 전환은 다음 프롬프트를 보낼 때, 약 60초 동안 입력이 없을 때, 또는 턴이 사용량 한도 오류로 이미 끝났을 때 일어납니다.
- **세션을 옮길 때 프롬프트가 사라지나요?** 아니요. 전환을 일으킨 프롬프트는 이전 계정에서 막히고 새 계정에서 다시 보내집니다. 텍스트만 넘어가고 붙여 넣은 이미지는 넘어가지 않습니다.
- **`/clear` 같은 슬래시 명령**은 지금 계정에서 실행됩니다. 전환은 그다음 일반 프롬프트에서 합니다.
- **턴 도중에 한도에 걸리면** 그 턴은 오류로 끝납니다. `asw`는 바로 옮기고 새 계정에서 `continue`를 보냅니다. 이 문장은 설정의 `resume_prompt`로 바꿀 수 있습니다.
- **"This session belongs to another account"**: `asw`는 자기가 띄우는 세션에 `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG=1`을 넣습니다. 그래도 이 대화상자가 프롬프트를 막으면 전환 실패로 보고 원래 계정으로 돌아갑니다.
- **쉬고 있는 계정의 사용량이 너무 낮게 보이나요?** `asw`는 그 계정으로 실행 중일 때만 사용량을 읽습니다. claude.ai나 다른 기기에서 그 계정을 썼다면 `asw status --refresh`를 실행하세요.
- **Orca 에이전트 탭**은 `claude`를 직접 띄우므로 `asw`가 감독할 수 없습니다. Orca 터미널에서 `asw`를 실행하세요.
- **`CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` 중 하나가 설정되어 있나요?** 모든 계정이 그 값을 쓰게 되므로 `asw`는 감독 없이 `claude`를 실행합니다. 계정을 돌려 쓰려면 해제하세요.

## 동작 방식

- 계정마다 `CLAUDE_CONFIG_DIR`을 따로 둡니다. Claude Code 문서가 여러 계정을 나란히 쓰는 방법으로 안내하는 방식입니다. 계정마다 로그인이 따로 있으므로 전환할 때 자격증명을 쓰지 않고, 다른 세션도 건드리지 않습니다. `~/.claude`의 기본 로그인은 `CLAUDE_CONFIG_DIR` 없이 실행합니다. Claude Code가 이 변수가 없을 때만 기본 로그인을 읽기 때문입니다.
- 세션 기록은 공유합니다. 각 계정 디렉터리의 `projects/`, `history.jsonl`, `todos/` 같은 항목은 `~/.claude`를 가리키는 심볼릭 링크라서, 어느 계정에서든 `claude --resume <id>`가 같은 transcript를 찾습니다.
- 사용량은 Claude Code가 statusline에 보내는 `rate_limits` 필드에서 읽습니다. 쓰던 statusline은 그대로 실행되고 똑같이 보입니다. 쉬고 있는 계정의 창은 리셋 시각이 지나면 0%로 봅니다.
- 훅과 statusline은 `claude --settings`로 그 실행에만 넣습니다.
- 옮길 때는 `claude`를 SIGTERM으로 끝내고 새 계정에서 `--resume <id> <프롬프트>`로 띄웁니다. 새 프로세스가 같은 세션을 열고 프롬프트를 받아들여야 전환을 확정합니다. 그렇지 않으면 원래 계정을 같은 방식으로 띄우고, 실패한 계정은 30분 동안 쉽니다.
- 옮기기 전에 폴더 신뢰와 온보딩 상태를 새 계정의 `.claude.json`에 복사합니다. 먼저 백업하고, 새 계정이 대화상자에서 멈추지 않게 하려는 것입니다.

## 데이터 위치

| 경로 | 내용 |
|---|---|
| `~/.autoswitcher/config.json` | 계정 목록, 임계치, `resume_prompt`, `base_config_dir` |
| `~/.autoswitcher/accounts/<이름>/` | `asw add`가 계정마다 만든 `CLAUDE_CONFIG_DIR` |
| `~/.autoswitcher/usage/<이름>.json` | 계정의 마지막 사용량 |
| `~/.autoswitcher/cooldown/<이름>.json` | 실패했거나 바닥난 계정을 다시 쓸 수 있는 시각 |
| `~/.autoswitcher/journal.jsonl` | 모든 전환 기록: begin, commit, rollback, rolled_back |
| `~/.autoswitcher/runs/<pid>/` | 실행 중인 `asw` 세션의 상태 |

`AUTOSWITCH_HOME`으로 위치를 바꿀 수 있습니다. 토큰은 이 파일들과 어떤 로그에도 남지 않습니다. 로그인 정보는 Claude Code가 두는 곳에 그대로 있습니다. macOS에서는 키체인, Linux에서는 계정 디렉터리의 `.credentials.json`입니다.

## 고급

### 설정

계정 목록은 `asw add`가 `~/.autoswitcher/config.json`에 관리합니다. 나머지 키는 직접 고칩니다.

```json
{
  "policy": {"five_hour": 90, "seven_day": 95, "cooldown_seconds": 1800},
  "resume_prompt": "continue",
  "base_config_dir": "~/.claude"
}
```

`base_config_dir`은 모든 계정이 기록을 공유하는 설정 디렉터리입니다.

### JSON 출력

`asw status --json`은 `{"accounts": [...], "next": 이름}`을 출력합니다. 계정마다 `five_hour`와 `seven_day`가 있고, 각각 `used_percentage`와 `resets_at`(epoch 초)을 담습니다. 그 밖에 `logged_in`, `plan`, `observed_at`, `source`, `cooldown`, `sessions`가 있습니다.

### 설치된 Claude Code 확인

이 저장소를 클론한 곳에서 실행합니다.

```bash
uv run python scripts/check_real_claude.py
```

로그인하지 않은 임시 설정 디렉터리로 실제 `claude`를 실행하므로 계정과 사용량을 쓰지 않습니다. `asw`가 기대는 Claude Code 동작 다섯 가지를 확인합니다. Claude Code를 업데이트한 뒤 다시 실행하세요.

내 계정 두 개로 실제 전환을 해 보려면 다음을 실행합니다.

```bash
uv run python scripts/e2e_two_accounts.py ~/.claude /path/to/other-config
```

첫 번째 계정의 세션을 두 번째 계정으로 옮기고, 이어서 전환이 실패하게 만든 뒤 세션이 돌아오는지 확인합니다. haiku로 짧은 턴 네 번만큼 사용량을 씁니다.

## 문서

- [docs/design.ko.md](docs/design.ko.md)는 계정마다 설정 디렉터리를 따로 두는 이유, 전환이 Stop 훅이 아니라 다음 프롬프트에서 일어나는 이유, 실패한 전환을 되돌리는 방법, claude-swap·cux·ccdaddy에서 가져온 것, 알려진 한계를 설명합니다. `asw`가 왜 세션을 옮겼는지, 또는 왜 옮기지 않았는지 알고 싶을 때 읽으세요.

`asw help`는 사용법 안내를 출력합니다. `asw <명령> -h`는 그 명령의 옵션을 보여 줍니다.

## 제거

```bash
uv tool uninstall autoswitcher
rm -rf ~/.autoswitcher
```

세션은 `~/.claude/projects`에 남습니다. macOS에서는 계정 디렉터리의 로그인이 키체인에 `Claude Code-credentials-<16진수 8자리>`로 남아 있으니, 지우려면 키체인 접근 앱에서 지우세요.

## 요구 사항

- macOS 또는 Linux
- Python 3.10 이상과 [uv](https://docs.astral.sh/uv/)
- Stop 훅 입력에 `background_tasks`가 있는 Claude Code (2.1.346에서 확인)

## 기여

```bash
uv run pytest
```

테스트는 실제 바이너리 대신 `tests/fake_claude.py`를 쓰므로 계정이 필요 없습니다. 재현하는 시나리오는 [docs/design.ko.md](docs/design.ko.md#테스트)에 있습니다.

## 라이선스

MIT
