from __future__ import annotations

import fnmatch
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cfgv
from pre_commit_ci_config import SCHEMA
from pre_commit_ci_config import yaml_load

CONFIG_FILE = ".pre-commit-config.yaml"
UPDATE_BRANCH = "cropshare-update-config"
PATCH_FILE = "cropshare.patch"
META_FILE = "cropshare.json"
COMMAND_PREFIX = "cropshare"

DEFAULT_AUTOFIX_COMMIT_MSG = (
    "[cropshare] auto fixes from pre-commit hooks\n"
    "\n"
    "for more information, see https://github.com/cropshareci/hooks\n"
)
DEFAULT_AUTOUPDATE_COMMIT_MSG = "[cropshare] pre-commit autoupdate"
SCHEDULES = ("weekly", "monthly", "quarterly")


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class CIConfig:
    autofix_commit_msg: str = DEFAULT_AUTOFIX_COMMIT_MSG
    autofix_prs: bool = True
    autoupdate_branch: str = ""
    autoupdate_commit_msg: str = DEFAULT_AUTOUPDATE_COMMIT_MSG
    autoupdate_schedule: str = "weekly"
    skip: tuple[str, ...] = ()
    submodules: bool = False
    history_rewrite: tuple[str, ...] = ()
    history_rewrite_notice: bool = True
    changed_files_only: bool = False
    history_rewrite_record_days: int = 30
    autoupdate: bool = True

    def rewrites(self, path: str) -> bool:
        name = path.rsplit("/", 1)[-1]
        return any(fnmatch.fnmatchcase(path, p) or fnmatch.fnmatchcase(name, p) for p in self.history_rewrite)

    @property
    def skip_env(self) -> str:
        return ",".join(self.skip)


def parse_text(text: str, filename: str = CONFIG_FILE) -> tuple[CIConfig, dict[str, Any]]:
    try:
        raw = yaml_load(text)
    except Exception as e:
        raise ConfigError(f"{filename}: invalid yaml: {e}") from e
    if not isinstance(raw, dict):
        raise ConfigError(f"{filename}: expected a mapping at the top level")
    try:
        cfgv.validate(raw, SCHEMA)
        validated = cfgv.apply_defaults(raw, SCHEMA)
    except cfgv.ValidationError as e:
        raise ConfigError(f"{filename}: {str(e).strip()}") from e
    user_ci = raw.get("ci") or {}
    ci = validated["ci"]
    history_rewrite = user_ci.get("history_rewrite", [])
    if isinstance(history_rewrite, str):
        history_rewrite = [history_rewrite]
    if not isinstance(history_rewrite, list) or not all(isinstance(p, str) and p for p in history_rewrite):
        raise ConfigError(f"{filename}: ci.history_rewrite must be a list of glob patterns")
    history_rewrite_notice = user_ci.get("history_rewrite_notice", True)
    if not isinstance(history_rewrite_notice, bool):
        raise ConfigError(f"{filename}: ci.history_rewrite_notice must be true or false")
    changed_files_only = user_ci.get("changed_files_only", False)
    if not isinstance(changed_files_only, bool):
        raise ConfigError(f"{filename}: ci.changed_files_only must be true or false")
    record_days = user_ci.get("history_rewrite_record_days", 30)
    if isinstance(record_days, bool) or not isinstance(record_days, int) or record_days < 0:
        raise ConfigError(f"{filename}: ci.history_rewrite_record_days must be a whole number of days, 0 or more")
    autoupdate_enabled = user_ci.get("autoupdate", True)
    if not isinstance(autoupdate_enabled, bool):
        raise ConfigError(f"{filename}: ci.autoupdate must be true or false")
    branch = ci["autoupdate_branch"]
    if branch == UPDATE_BRANCH:
        raise ConfigError(f"{filename}: ci.autoupdate_branch cannot be {UPDATE_BRANCH!r}")
    config = CIConfig(
        autofix_commit_msg=(
            ci["autofix_commit_msg"] if "autofix_commit_msg" in user_ci else DEFAULT_AUTOFIX_COMMIT_MSG
        ),
        autofix_prs=ci["autofix_prs"],
        autoupdate_branch=branch,
        autoupdate_commit_msg=(
            ci["autoupdate_commit_msg"] if "autoupdate_commit_msg" in user_ci else DEFAULT_AUTOUPDATE_COMMIT_MSG
        ),
        autoupdate_schedule=ci["autoupdate_schedule"],
        skip=tuple(ci["skip"]),
        submodules=ci["submodules"],
        history_rewrite=tuple(history_rewrite),
        history_rewrite_notice=history_rewrite_notice,
        changed_files_only=changed_files_only,
        history_rewrite_record_days=record_days,
        autoupdate=autoupdate_enabled,
    )
    return config, raw


def load(path: str | Path = CONFIG_FILE) -> tuple[CIConfig, dict[str, Any]]:
    path = Path(path)
    if not path.is_file():
        raise ConfigError(f"{path.name} not found in the repository root")
    return parse_text(path.read_text(encoding="utf-8"), path.name)
