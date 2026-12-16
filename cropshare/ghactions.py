from __future__ import annotations

import contextlib
import json
import os
import secrets
import sys
from collections.abc import Iterator
from typing import Any


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def repository() -> str:
    return env("GITHUB_REPOSITORY")


def event_name() -> str:
    return env("GITHUB_EVENT_NAME")


def event() -> dict[str, Any]:
    path = env("GITHUB_EVENT_PATH")
    if not path or not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _append(var: str, text: str) -> None:
    path = env(var)
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        f.write(text)


def set_output(name: str, value: object) -> None:
    if isinstance(value, bool):
        value = "true" if value else "false"
    value = str(value)
    if "\n" in value:
        delimiter = f"CROPSHARE_{secrets.token_hex(8)}"
        _append("GITHUB_OUTPUT", f"{name}<<{delimiter}\n{value}\n{delimiter}\n")
    else:
        _append("GITHUB_OUTPUT", f"{name}={value}\n")


def add_summary(markdown: str) -> None:
    _append("GITHUB_STEP_SUMMARY", markdown.rstrip("\n") + "\n\n")


def _escape_data(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def error(message: str) -> None:
    print(f"::error::{_escape_data(message)}", flush=True)


def warning(message: str) -> None:
    print(f"::warning::{_escape_data(message)}", flush=True)


def notice(message: str) -> None:
    print(f"::notice::{_escape_data(message)}", flush=True)


@contextlib.contextmanager
def group(title: str) -> Iterator[None]:
    print(f"::group::{title}", flush=True)
    try:
        yield
    finally:
        print("::endgroup::", flush=True)
        sys.stdout.flush()
