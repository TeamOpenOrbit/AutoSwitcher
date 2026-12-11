"""State under AUTOSWITCH_HOME. Each file has one writer, so nothing here locks."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from autoswitcher.domain import Policy, Usage

NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class ConfigError(ValueError):
    pass


def home() -> Path:
    return Path(os.environ.get("AUTOSWITCH_HOME") or "~/.autoswitcher").expanduser()


def atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def read_json(path: Path, default: Any = None) -> Any:
    """`default` when missing; raises ValueError when the file is not JSON."""
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def append_jsonl(path: Path, obj: dict) -> None:
    # One write() on an O_APPEND fd, so concurrent hook processes never interleave lines.
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    try:
        os.write(fd, (json.dumps(obj) + "\n").encode())
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Account:
    name: str
    config_dir: str


@dataclass(frozen=True)
class Config:
    accounts: tuple[Account, ...] = ()
    policy: Policy = Policy()
    resume_prompt: str = "continue"
    base_config_dir: str = field(default_factory=lambda: os.path.expanduser("~/.claude"))

    @property
    def names(self) -> list[str]:
        return [a.name for a in self.accounts]

    def account(self, name: str) -> Optional[Account]:
        return next((a for a in self.accounts if a.name == name), None)


def load_config() -> Config:
    try:
        raw = read_json(home() / "config.json", {})
        accounts = tuple(Account(str(a["name"]), os.path.expanduser(str(a["config_dir"]))) for a in raw.get("accounts", []))
        bad = [a.name for a in accounts if not NAME_RE.match(a.name)]
        if bad:
            raise ValueError(f"bad account name {bad[0]!r}")
        pol = raw.get("policy", {})
        policy = Policy(
            five_hour=float(pol.get("five_hour", Policy.five_hour)),
            seven_day=float(pol.get("seven_day", Policy.seven_day)),
            cooldown_seconds=int(pol.get("cooldown_seconds", Policy.cooldown_seconds)),
        )
        defaults = Config()
        return Config(
            accounts=accounts,
            policy=policy,
            resume_prompt=str(raw.get("resume_prompt", defaults.resume_prompt)),
            base_config_dir=os.path.expanduser(str(raw.get("base_config_dir", defaults.base_config_dir))),
        )
    except (AttributeError, KeyError, TypeError, ValueError) as e:
        raise ConfigError(f"{home() / 'config.json'}: {e}") from None


def save_config(cfg: Config) -> None:
    atomic_write_json(
        home() / "config.json",
        {
            "accounts": [asdict(a) for a in cfg.accounts],
            "policy": asdict(cfg.policy),
            "resume_prompt": cfg.resume_prompt,
            "base_config_dir": cfg.base_config_dir,
        },
    )


def read_usage(name: str) -> Optional[Usage]:
    try:
        raw = read_json(home() / "usage" / f"{name}.json")
        return Usage.from_json(raw) if raw else None
    except (ValueError, KeyError, TypeError):
        return None


def write_usage(name: str, usage: Usage) -> None:
    atomic_write_json(home() / "usage" / f"{name}.json", usage.to_json())


def cooldown(name: str, now: float) -> Optional[dict]:
    """The active cooldown record {until, reason}, or None."""
    try:
        raw = read_json(home() / "cooldown" / f"{name}.json")
        return raw if raw and float(raw["until"]) > now else None
    except (ValueError, KeyError, TypeError):
        return None


def set_cooldown(name: str, until: float, reason: str) -> None:
    atomic_write_json(home() / "cooldown" / f"{name}.json", {"until": until, "reason": reason})


def journal(**entry) -> None:
    append_jsonl(home() / "journal.jsonl", {"ts": time.time(), **entry})


def run_dir(pid: int) -> Path:
    return home() / "runs" / str(pid)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def live_runs() -> dict[int, dict]:
    """pid -> that run's state.json ({} until it writes one). Removes dirs of dead runs."""
    out = {}
    runs = home() / "runs"
    for d in sorted(runs.iterdir()) if runs.is_dir() else []:
        if not d.name.isdigit():
            continue
        if not _alive(int(d.name)):
            shutil.rmtree(d, ignore_errors=True)
            continue
        try:
            out[int(d.name)] = read_json(d / "state.json", {})
        except ValueError:
            out[int(d.name)] = {}
    return out
