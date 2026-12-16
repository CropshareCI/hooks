from __future__ import annotations

import base64
import os
import subprocess
from pathlib import Path

BASE = ("git", "-c", "protocol.version=2", "-c", "core.hooksPath=/dev/null", "-c", "advice.detachedHead=false")


class GitError(Exception):
    pass


def git(
    *args: str,
    cwd: str | Path,
    check: bool = True,
    env: dict[str, str] | None = None,
    input_bytes: bytes | None = None,
) -> subprocess.CompletedProcess[bytes]:
    proc = subprocess.run(
        (*BASE, *args),
        cwd=cwd,
        input=input_bytes,
        capture_output=True,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})},
    )
    if check and proc.returncode != 0:
        command = " ".join(redacted(args))
        raise GitError(f"git {command} failed ({proc.returncode}): {proc.stderr.decode(errors='replace').strip()}")
    return proc


def redacted(args: tuple[str, ...]) -> list[str]:
    shown: list[str] = []
    for index, arg in enumerate(args):
        if "extraheader" in arg.lower():
            continue
        if arg == "-c" and index + 1 < len(args) and "extraheader" in args[index + 1].lower():
            continue
        shown.append(arg)
    return shown


def output(*args: str, cwd: str | Path) -> str:
    return git(*args, cwd=cwd).stdout.decode().strip()


def auth_args(token: str, server_url: str) -> tuple[str, ...]:
    if not token:
        return ()
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return ("-c", f"http.{server_url.rstrip('/')}/.extraheader=AUTHORIZATION: basic {basic}")


def init(cwd: str | Path) -> None:
    Path(cwd).mkdir(parents=True, exist_ok=True)
    git("init", "--quiet", cwd=cwd)


def fetch_checkout(
    cwd: str | Path,
    remote_url: str,
    ref: str,
    *,
    token: str = "",
    server_url: str = "https://github.com",
    depth: int = 1,
) -> str:
    init(cwd)
    depth_args = (f"--depth={depth}",) if depth else ()
    git(*auth_args(token, server_url), "fetch", "--quiet", "--no-tags", *depth_args, remote_url, ref, cwd=cwd)
    git("checkout", "--quiet", "--force", "FETCH_HEAD", cwd=cwd)
    return output("rev-parse", "HEAD", cwd=cwd)


def update_submodules(cwd: str | Path, *, token: str = "", server_url: str = "https://github.com") -> None:
    git(*auth_args(token, server_url), "submodule", "update", "--init", "--recursive", "--depth=1", cwd=cwd)


def has_tracked_changes(cwd: str | Path) -> bool:
    git("update-index", "-q", "--refresh", cwd=cwd, check=False)
    return git("diff-index", "--quiet", "--no-ext-diff", "HEAD", "--", cwd=cwd, check=False).returncode == 1


def diff_binary(cwd: str | Path) -> bytes:
    return git("diff", "--binary", "--no-ext-diff", "--no-color", "HEAD", "--", cwd=cwd).stdout


def apply_patch(cwd: str | Path, patch: bytes) -> None:
    git("apply", "--index", "--whitespace=nowarn", "-", cwd=cwd, input_bytes=patch)


def head_author_email(cwd: str | Path) -> str:
    return output("log", "-1", "--format=%ae", cwd=cwd)


def commit(cwd: str | Path, message: str, name: str, email: str, *, all_tracked: bool = True) -> str:
    identity = {
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name,
        "GIT_COMMITTER_EMAIL": email,
    }
    flags = ("--all",) if all_tracked else ()
    git("commit", "--quiet", "--no-verify", "--no-edit", *flags, "--file=-", cwd=cwd, env=identity, input_bytes=message.encode())
    return output("rev-parse", "HEAD", cwd=cwd)


def push(
    cwd: str | Path,
    remote_url: str,
    refspec: str,
    *,
    token: str = "",
    server_url: str = "https://github.com",
    force: bool = False,
) -> None:
    flags = ("--force",) if force else ()
    git(*auth_args(token, server_url), "push", "--quiet", *flags, remote_url, refspec, cwd=cwd)
