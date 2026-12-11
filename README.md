# AutoSwitcher

`autoswitch`는 Claude Code 구독 계정 여러 개(Pro, Max)를 번갈아 쓰게 해 주는 CLI입니다. `claude` 대신 `autoswitch run`으로 실행합니다. 지금 쓰는 계정의 5시간 또는 7일 사용량이 임계치를 넘으면 턴이 끝난 경계에서 다른 계정으로 옮기고, 같은 세션을 `--resume`으로 이어 갑니다. 새 계정이 뜨지 않으면 원래 계정과 세션으로 되돌립니다.

Orca 터미널과 일반 터미널에서 똑같이 동작합니다. 사용자의 `settings.json`을 고치지 않습니다. 훅과 statusline은 `claude --settings`로 그 실행에만 넣습니다.

## 설치

Python 3.10 이상과 [uv](https://docs.astral.sh/uv/)가 필요합니다.

```sh
uv tool install git+https://github.com/TeamOpenOrbit/AutoSwitcher
autoswitch --help
```

저장소를 받아서 개발용으로 설치하려면 다음을 실행합니다.

```sh
git clone https://github.com/TeamOpenOrbit/AutoSwitcher && cd AutoSwitcher
uv tool install --editable .
```

## 빠른 시작

1. 계정을 등록합니다. 계정마다 한 번씩 브라우저 로그인 창이 열립니다.

	```sh
	autoswitch add work
	autoswitch add personal
	autoswitch add spare
	```

	이미 로그인된 설정 디렉터리가 있으면 로그인 없이 그 디렉터리를 등록합니다.

	```sh
	autoswitch add work --config-dir "/path/to/existing/claude-config"
	```

2. 세 계정의 상태를 한 화면에서 확인합니다.

	```sh
	autoswitch status
	```

3. `claude` 대신 실행합니다. `claude`에 주던 옵션은 그대로 넘기면 됩니다.

	```sh
	autoswitch run --allow-dangerously-skip-permissions
	```

	셸에서 `claude`를 이 명령으로 바꾸려면 alias를 겁니다.

	```sh
	alias claude='autoswitch run'
	```

## 명령

| 명령 | 하는 일 |
| --- | --- |
| `autoswitch status [--json] [--refresh]` | 계정별 로그인 상태, 5시간과 7일 사용률, 리셋 시각, 데이터 나이, 그 계정으로 실행 중인 세션을 보여 줍니다. `--refresh`는 비공식 사용량 API로 쉬고 있는 계정의 숫자를 갱신합니다. |
| `autoswitch run [--account NAME] [--dry-run] [claude 옵션...]` | 자동 전환 모드로 `claude`를 실행합니다. `--dry-run`은 전환 판단만 기록하고 실제로 끊거나 다시 띄우지 않습니다. |
| `autoswitch switch NAME [--run PID] [--dry-run]` | 실행 중인 세션을 다음 안전한 경계에서 `NAME` 계정으로 옮기도록 요청합니다. 세션 안에서 `!autoswitch switch NAME`으로 부르면 그 세션만 대상이 됩니다. 밖에서 부를 때 실행 중인 세션이 여럿이면 `--run`에 `status`의 SESSIONS 열에 나온 PID를 줍니다. |
| `autoswitch add NAME [--config-dir PATH]` | 계정을 등록합니다. `--config-dir`이 없으면 관리용 디렉터리를 만듭니다. 그 디렉터리가 로그인되어 있지 않으면 `claude auth login`을 실행합니다. |

`-p`(`--print`)를 쓰거나 `mcp`, `auth`, `doctor` 같은 하위 명령을 주면 감독 없이 가장 여유 있는 계정으로 `claude`를 바로 실행합니다.

설정은 `~/.autoswitcher/config.json`에 있습니다. `AUTOSWITCH_HOME`으로 위치를 바꿀 수 있습니다.

```json
{
	"accounts": [{"name": "work", "config_dir": "~/.autoswitcher/accounts/work"}],
	"policy": {"five_hour": 90, "seven_day": 95, "cooldown_seconds": 1800},
	"resume_prompt": "continue",
	"base_config_dir": "~/.claude"
}
```

## 동작 방식

`autoswitch run`은 `claude`의 부모 프로세스로 남아 감독합니다. 터미널 입출력은 `claude`가 직접 씁니다. 감독 프로세스는 훅이 남기는 이벤트 파일만 읽습니다.

1. 시작할 때 사용량 여유가 가장 큰 계정을 고르고, 그 계정의 `CLAUDE_CONFIG_DIR`로 `claude`를 띄웁니다.
2. statusline 명령이 `rate_limits`를 받을 때마다 그 계정의 사용량 파일을 갱신합니다. 원래 쓰던 statusline 출력은 그대로 이어서 보여 줍니다.
3. `Stop` 훅이 오면 감독 프로세스가 전환 여부를 판단합니다. 임계치를 넘었고, `background_tasks`가 비어 있고, 대상 계정이 로그인되어 있으면 전환을 예약합니다.
4. 예약된 상태에서 다음 경계가 오면 실제로 전환합니다. 경계는 세 가지입니다.
	- 사용자가 다음 프롬프트를 보냅니다. `UserPromptSubmit` 훅이 그 프롬프트를 막고 감독 프로세스에 넘깁니다. 새 계정에서 그 프롬프트를 그대로 다시 보냅니다. `/`로 시작하는 프롬프트(`/exit`, `/clear` 같은 명령)는 막지 않고 지금 계정에서 실행합니다. 전환은 그다음 일반 프롬프트에서 합니다.
	- 사용자가 자리를 비워 `Notification`의 `idle_prompt`가 옵니다.
	- 턴이 `StopFailure`로 끝났고 오류가 `rate_limit`처럼 계정 문제입니다. 이때는 예약 없이 바로 전환하고 `resume_prompt`를 보냅니다.
5. 전환은 `claude`에 `SIGTERM`을 보내 정상 종료시킨 뒤, 새 계정으로 `claude --resume <session_id> [프롬프트]`를 띄우는 방식입니다.
6. 새 프로세스가 같은 세션 ID로 `SessionStart`를 보내고, 넘긴 프롬프트를 받아들이면 전환을 확정합니다. 그 전에 프로세스가 죽거나 제한 시간이 지나면 원래 계정으로 같은 세션을 다시 띄웁니다.

모든 전환 단계는 `~/.autoswitcher/journal.jsonl`에 남습니다.

## 설계 결정과 이유

### 기존 도구에서 가져온 것과 새로 만든 것

[claude-swap](https://github.com/realiti4/claude-swap), [cux](https://github.com/inulute/cux), [ccdaddy](https://github.com/Kweiza/ccdaddy)를 먼저 분석했습니다. 세 도구 모두 기본 동작은 하나뿐인 전역 로그인(키체인 항목과 `.claude.json`의 `oauthAccount`)을 그 자리에서 바꿔 끼우는 방식입니다. 그래서 같은 머신에서 돌고 있는 다른 세션까지 작업 도중에 계정이 바뀝니다. Claude Code 2.1.333부터는 열려 있는 세션이 "This session belongs to another account"에서 멈춥니다. 요구사항 4(작업 중에 끊지 않기)와 맞지 않으므로 세 도구를 의존성으로 쓰지 않았습니다. 대신 설계와 검증된 사실을 가져왔습니다.

| 가져온 것 | 출처 |
| --- | --- |
| 훅이 감독 프로세스별 파일에 이벤트를 남기고 감독 프로세스가 폴링하는 구조. 감독 밖에서는 훅이 아무 일도 하지 않는 규칙 | cux |
| 재실행할 때 세션 관련 플래그를 걸러 내는 방식. 끊기 전에 transcript 쓰기가 멈추기를 기다리는 방식 | cux |
| 창별 임계치, 쿨다운, 쉬고 있는 계정은 리셋 시각이 지나면 0%로 보는 판단 규칙 | claude-swap, ccdaddy |
| `CLAUDE_CONFIG_DIR`별 키체인 서비스 이름 규칙(`Claude Code-credentials-` + 경로 SHA-256 앞 8자리) | claude-swap, ccdaddy. 이 머신의 Orca 프로필 두 개로 직접 확인 |
| 비공식 `/api/oauth/usage` 요청 형식(`anthropic-beta: oauth-2025-04-20`)과 시간당 약 30회 한도 | claude-swap, cux, ccdaddy |
| 계정별 `CLAUDE_CONFIG_DIR`에 `projects/`를 공유 링크로 거는 방식 | claude-swap 세션 모드, Orca |

새로 만든 것은 요구사항 4와 5입니다. 세 도구 중 어느 것도 `background_tasks`를 확인하지 않고, 전환에 실패했을 때 원래 계정과 세션으로 돌아가지 않습니다.

### 계정 분리: 자격증명 교체 대신 계정별 `CLAUDE_CONFIG_DIR`

계정마다 `CLAUDE_CONFIG_DIR`을 따로 둡니다. 공식 문서의 [환경 변수 표](https://code.claude.com/docs/en/env-vars)가 여러 계정을 나란히 쓰는 방법으로 이것을 안내합니다. 디렉터리마다 키체인 항목이 따로 생기므로, 전환할 때 자격증명을 전혀 쓰지 않습니다. 다른 세션은 영향을 받지 않고, refresh token 회전 경합도 없고, 되돌릴 자격증명 상태도 없습니다.

요구사항 3(세션 맥락 유지)의 걸림돌은 세션 기록입니다. `CLAUDE_CONFIG_DIR`을 바꾸면 기록이 `<config>/projects/`로 갈라져서, 다른 계정에서는 `--resume <id>`가 세션을 찾지 못합니다. 그래서 관리용 계정 디렉터리의 `projects/`, `history.jsonl`, `todos/`, `file-history/` 같은 항목을 `base_config_dir`(기본값 `~/.claude`)로 향하는 심볼릭 링크로 만듭니다. 모든 계정이 같은 transcript 파일을 읽고 쓰므로 어느 계정에서든 같은 세션 ID로 resume됩니다. Orca도 계정 프로필마다 `projects/`를 `~/.claude/projects`로 링크해 같은 문제를 풉니다.

`.claude.json`은 계정마다 따로 둡니다. 여기에 `oauthAccount`가 들어 있기 때문입니다. 대신 전환 직전에 현재 계정에서 이미 수락한 폴더 신뢰(`hasTrustDialogAccepted`)와 온보딩 완료 표시를 대상 계정에 복사합니다. 이 복사가 없으면 새 계정에서 신뢰 대화상자가 떠서 훅이 실행되지 않고, 전환이 실패로 처리됩니다. 쓰기 전에 백업하고, 임시 파일에 쓴 뒤 rename합니다.

ccdaddy는 `CLAUDE_SECURESTORAGE_CONFIG_DIR`로 자격증명 저장소만 나누는 방법을 씁니다. 공식 문서에 없는 변수라서 쓰지 않았습니다.

### 사용량: statusline `rate_limits`가 기본, 비공식 API는 어댑터 하나에 격리

[statusline](https://code.claude.com/docs/en/statusline)은 stdin JSON의 `rate_limits.five_hour`와 `rate_limits.seven_day`로 `used_percentage`와 `resets_at`(epoch 초)을 줍니다. 공식 경로지만 지금 그 세션이 쓰는 계정의 값만 줍니다. 쉬고 있는 계정은 마지막으로 본 값과 리셋 시각으로 계산합니다. 리셋 시각이 지난 창은 0%입니다. 다른 기기나 claude.ai 웹에서 쓴 양은 이 방식으로 보이지 않습니다.

그 빈틈은 `status --refresh`가 메웁니다. 비공식 `GET /api/oauth/usage`를 `src/autoswitcher/usage_api.py` 한 파일에만 둡니다. 계정의 access token을 읽기만 하고 갱신하지 않습니다. token이 만료되었으면 그 계정은 "오래된 값"으로 남깁니다. 엔드포인트가 바뀌면 이 파일만 고치면 됩니다.

### 전환 시점: `Stop`에서 예약하고, 다음 경계에서 실행

`Stop` 훅만으로는 안전한 시점을 증명할 수 없습니다. 다른 플러그인의 `Stop` 훅이 `decision: "block"`을 돌려주면 Claude가 턴을 이어 가는데, 우리 훅은 그 결과를 볼 수 없습니다. 그래서 `Stop`에서는 판단과 예약만 하고, 실제로 끊는 시점은 턴이 확실히 끝났다고 Claude Code가 알려 주는 신호로 정했습니다.

- `UserPromptSubmit`은 이전 턴이 끝나고 새 턴이 시작되기 전에 실행됩니다. 이 훅이 프롬프트를 막으면 그 프롬프트는 처리되지 않습니다.
- `idle_prompt`는 응답이 끝나고 약 60초 동안 입력이 없고 백그라운드 에이전트도 없을 때만 옵니다.
- `StopFailure`는 API 오류로 턴이 끝났을 때 `Stop` 대신 실행되고, 턴을 이어 가게 할 수 없습니다.

백그라운드 작업은 [`Stop` 입력의 `background_tasks`](https://code.claude.com/docs/en/hooks#stop-input)로 확인합니다. 배열에 항목이 있으면 셸, 서브에이전트, 모니터 같은 작업이 아직 돌고 있다는 뜻이므로 예약하지 않습니다. 이 필드가 없으면 안전을 증명할 수 없으므로 역시 예약하지 않습니다. `StopFailure` 입력에는 이 필드가 없습니다. 그래서 `claude`의 자식 프로세스 중에 Bash 도구가 띄운 셸이 남아 있는지 `ps`로 확인합니다.

다른 계정으로 시작한 세션을 resume하면 Claude Code가 "This session belongs to another account" 대화상자로 첫 메시지를 막습니다. 감독 프로세스는 자식에 `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG=1`을 넣습니다. 공식 문서에는 없고, 2.1.345 바이너리에 있는 것을 확인했습니다. 이 변수가 듣지 않아도 넘긴 프롬프트가 처리되지 않으면 전환 실패로 판정되어 원래 계정으로 돌아갑니다.

### 실패 복구: 확인 기간과 되돌리기

전환은 다음 상태 기계를 따릅니다.

```text
RUNNING --경계--> PROBATION(새 계정) --SessionStart(같은 ID) + 프롬프트 수락--> RUNNING(새 계정)
                  PROBATION --종료, 제한 시간, 계정 오류--> ROLLBACK(원래 계정)
                  ROLLBACK --SessionStart(같은 ID)--> RUNNING(원래 계정)
                  ROLLBACK --실패--> 종료. 수동 resume 명령을 출력
```

넘긴 프롬프트는 되돌릴 때도 같이 넘기므로 잃어버리지 않습니다. 실패한 계정은 `cooldown_seconds` 동안 후보에서 빠집니다. 전환하는 동안 바뀌는 상태는 감독 프로세스의 메모리와 저널뿐입니다. 자격증명과 다른 세션은 건드리지 않으므로 되돌릴 대상이 세션 하나로 줄어듭니다.

### 상태 파일

| 경로 | 쓰는 쪽 |
| --- | --- |
| `config.json` | `add` |
| `usage/<계정>.json` | 그 계정으로 도는 세션의 statusline |
| `cooldown/<계정>.json` | 감독 프로세스 |
| `runs/<pid>/events.jsonl` | 그 감독 프로세스의 `claude`가 실행한 훅 |
| `runs/<pid>/armed.json`, `state.json`, `settings.json` | 그 감독 프로세스 |
| `runs/<pid>/request.json` | `switch`. 감독 프로세스가 읽은 뒤 지움 |
| `journal.jsonl` | 감독 프로세스. 추가만 함 |

파일마다 쓰는 쪽을 하나로 나눠서 잠금이 필요 없게 했습니다. JSON 파일은 임시 파일에 쓴 뒤 rename합니다. 토큰은 어떤 파일과 로그에도 남기지 않습니다.

## 테스트

실제 계정과 사용량을 쓰지 않습니다. `tests/fake_claude.py`가 `claude`를 흉내 냅니다. 이 가짜는 `--settings`로 받은 훅과 statusline을 실제로 실행하고, 공유 `projects/`의 transcript로 resume하고, `SIGTERM`을 받으면 종료합니다.

```sh
uv run pytest
```

`tests/test_scenarios.py`가 다음 시나리오를 재현합니다.

- 작업 중 한도 임박, 경계에서 전환, resume: 턴 도중 사용률이 92%가 되어도 도구 실행이 끝날 때까지 끊지 않습니다. 다음 프롬프트에서 다른 계정으로 옮기고 같은 세션의 이전 대화를 읽습니다.
- 백그라운드 작업 중에는 예약하지 않음
- 전환 실패 후 복구: 새 계정이 시작하자마자 죽거나 `SessionStart`를 보내지 않으면 원래 계정으로 같은 세션과 같은 프롬프트를 되살립니다. 자격증명 파일은 바이트 단위로 그대로입니다.
- 새 계정이 세션은 열었지만 넘긴 프롬프트를 받지 않으면("This session belongs to another account" 대화상자가 첫 메시지를 막는 경우) 확인 기간이 끝날 때 원래 계정으로 되돌림
- 대상 계정이 로그인되어 있지 않으면 끊지 않음
- `idle_prompt`가 오면 프롬프트 없이 옮기고, `StopFailure`의 `rate_limit`이면 바로 옮기면서 `resume_prompt`를 보냄
- `autoswitch switch`로 요청하면 쉬고 있는 세션을 다음 프롬프트에서 옮김
- `--dry-run`은 판단만 기록하고 대상 계정의 `.claude.json`도 건드리지 않음

실제 `claude` 바이너리와 맞는지는 `scripts/check_real_claude.py`로 확인합니다. 로그인하지 않은 임시 `CLAUDE_CONFIG_DIR`만 쓰므로 계정과 사용량을 쓰지 않습니다. Claude Code를 업데이트한 뒤에 다시 실행하세요.

```sh
uv run python scripts/check_real_claude.py
```

이 스크립트는 다섯 가지를 확인합니다. `--settings`로 넣은 훅이 실행되는지, 예약된 상태에서 `UserPromptSubmit`이 프롬프트를 막고 넘기는지, `SIGTERM`으로 종료되는지, `projects/`를 공유하는 다른 설정 디렉터리에서 같은 세션 ID로 resume되는지, 공유하지 않으면 resume이 실패하고 프로세스가 끝나는지입니다. Claude Code 2.1.345에서 모두 통과했습니다.

## 알려진 한계

- 사용량은 그 계정으로 `autoswitch run`을 돌릴 때만 갱신됩니다. 쉬고 있는 계정을 다른 곳에서 썼다면 `status --refresh`를 실행하기 전까지 숫자가 낮게 보입니다.
- 프롬프트를 넘길 때는 텍스트만 넘어갑니다. 붙여 넣은 이미지는 새 계정으로 넘어가지 않습니다.
- `StopFailure` 뒤의 백그라운드 셸 확인은 프로세스 목록을 보는 추정입니다. 공식 필드가 없기 때문입니다.
- Orca 에이전트 탭처럼 다른 프로그램이 `claude`를 직접 띄우면 감독할 수 없습니다. 그 터미널 안에서 `autoswitch run`을 실행해야 합니다.
- 관리용 계정 디렉터리의 `settings.json`은 `base_config_dir`의 파일을 가리키는 링크입니다. Claude Code가 이 링크를 일반 파일로 바꿔 쓰면 그 계정의 설정이 따로 놀게 됩니다. `autoswitch`는 실제 파일을 덮어쓰지 않습니다.
- `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`이 설정되어 있으면 계정을 바꿔도 의미가 없으므로 자동 전환을 끕니다.
- 로그인한 실제 계정 두 개로 처음부터 끝까지 전환해 보지는 않았습니다. 특히 `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG`가 "This session belongs to another account" 대화상자를 실제로 끄는지는 확인하지 못했습니다. 끄지 못하면 넘긴 프롬프트가 처리되지 않으므로 원래 계정으로 되돌아갑니다.
- 사용자가 직접 `--settings`를 넘기면 `autoswitch`의 `--settings`와 어떻게 합쳐지는지 확인하지 않았습니다.
- 넘겨받은 프롬프트가 `-`로 시작하거나 `doctor`처럼 하위 명령 이름과 같으면 재실행할 때 `claude`가 옵션이나 하위 명령으로 읽을 수 있습니다.
- 대상 계정으로 다른 `claude`가 떠 있으면, 그 프로세스와 `autoswitch`가 대상의 `.claude.json`을 같은 순간에 쓸 때 한쪽 변경이 사라질 수 있습니다. 쓰기 전에 `.claude.json.autoswitch-backup`을 남깁니다.
- macOS와 Linux만 지원합니다.
