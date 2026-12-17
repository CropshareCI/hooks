from __future__ import annotations

import argparse
import dataclasses
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from dataclasses import dataclass
from datetime import datetime
from datetime import timezone
from pathlib import Path
from typing import Any

from cropshare import config
from cropshare import ghactions
from cropshare import gitutil
from cropshare.github import GitHub
from cropshare.github import GitHubError

BODY_MARKER = "<!-- cropshare-autoupdate -->"
QUARTER_MONTHS = (1, 4, 7, 10)
TIMEOUT_EXIT_CODE = 124
SKIPPED_REPOS = ("local", "meta")
NO_UPDATES_COMMENT = "Every hook is up to date on the base branch, so this update is no longer needed. Closing."


class AutoupdateError(Exception):
    pass


@dataclass(frozen=True)
class Update:
    repo: str
    old: str
    new: str


@dataclass(frozen=True)
class AutoupdateResult:
    updated: bool
    pr_url: str
    base: str
    updates: tuple[Update, ...]
    message: str
    skipped: bool = False


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def is_due(schedule: str, now: datetime) -> bool:
    if schedule == "weekly":
        return True
    if schedule == "monthly":
        return now.day <= 7
    if schedule == "quarterly":
        return now.month in QUARTER_MONTHS and now.day <= 7
    raise ValueError(f"unknown autoupdate schedule {schedule!r}")


def _repos(raw: dict[str, Any]) -> list[dict[str, Any]]:
    repos = raw.get("repos") or []
    return [r for r in repos if isinstance(r, dict)]


def rev_updates(before: dict[str, Any], after: dict[str, Any]) -> list[Update]:
    updates = []
    for old, new in zip(_repos(before), _repos(after)):
        url = old.get("repo")
        if url in SKIPPED_REPOS or url != new.get("repo"):
            continue
        old_rev, new_rev = str(old.get("rev", "")), str(new.get("rev", ""))
        if old_rev != new_rev:
            updates.append(Update(repo=url, old=old_rev, new=new_rev))
    return updates


def display_name(repo_url: str) -> str:
    name = re.sub(r"^[A-Za-z][A-Za-z0-9+.-]*://", "", repo_url).rstrip("/")
    return name.removesuffix(".git")


def compare_url(update: Update, server_url: str = "") -> str:
    parts = urllib.parse.urlsplit(update.repo)
    linkable_hosts = {"github.com"}
    server = urllib.parse.urlsplit(server_url)
    if server.scheme == "https" and server.netloc:
        linkable_hosts.add(server.netloc.lower())
    if parts.scheme != "https" or parts.netloc.lower() not in linkable_hosts:
        return ""
    path = parts.path.rstrip("/").removesuffix(".git").strip("/")
    if path.count("/") != 1:
        return ""
    old = urllib.parse.quote(update.old, safe="")
    new = urllib.parse.quote(update.new, safe="")
    return f"https://{parts.netloc}/{path}/compare/{old}...{new}"


def render_line(update: Update, server_url: str = "") -> str:
    label = f"{display_name(update.repo)}: {update.old} → {update.new}"
    link = compare_url(update, server_url)
    return f"- [{label}]({link})" if link else f"- {label}"


def render_body(updates: list[Update], server_url: str = "") -> str:
    lines = ["updates:", *(render_line(u, server_url) for u in updates), BODY_MARKER]
    return "\n".join(lines) + "\n"


def pre_commit_command() -> list[str]:
    executable = shutil.which("pre-commit")
    return [executable] if executable else [sys.executable, "-m", "pre_commit"]


def docker_command(workdir: str, *, image: str, docker: str, name: str) -> list[str]:
    return [
        docker,
        "run",
        "--rm",
        "--name",
        name,
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--env",
        "HOME=/tmp",
        "--env",
        "GIT_TERMINAL_PROMPT=0",
        "--env",
        "GIT_CONFIG_COUNT=1",
        "--env",
        "GIT_CONFIG_KEY_0=safe.directory",
        "--env",
        "GIT_CONFIG_VALUE_0=*",
        "--volume",
        f"{workdir}:{workdir}",
        "--workdir",
        workdir,
        image,
        "pre-commit",
        "autoupdate",
    ]


def run_pre_commit_autoupdate(
    workdir: Path,
    pre_commit_home: Path,
    *,
    sandbox: str = "none",
    image: str = "",
    docker: str = "docker",
    timeout: int = 900,
) -> int:
    container = ""
    if sandbox == "docker":
        container = f"cropshare-autoupdate-{secrets.token_hex(6)}"
        command = docker_command(str(workdir), image=image, docker=docker, name=container)
        env = dict(os.environ)
    else:
        command = [*pre_commit_command(), "autoupdate"]
        env = {**os.environ, "PRE_COMMIT_HOME": str(pre_commit_home), "GIT_TERMINAL_PROMPT": "0"}
    with ghactions.group("pre-commit autoupdate"):
        try:
            proc = subprocess.run(
                command,
                cwd=workdir,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as e:
            print((e.output or b"").decode(errors="replace"), flush=True)
            if container:
                subprocess.run([docker, "kill", container], capture_output=True, check=False)
            print(f"pre-commit autoupdate timed out after {timeout}s", flush=True)
            return TIMEOUT_EXIT_CODE
        print(proc.stdout.decode(errors="replace"), flush=True)
        return proc.returncode


def read_ci_config(gh: GitHub, repo: str, ref: str) -> config.CIConfig:
    text = gh.file_at(repo, config.CONFIG_FILE, ref)
    if text is None:
        raise config.ConfigError(f"{config.CONFIG_FILE} not found on branch {ref!r}")
    ci, _ = config.parse_text(text)
    return ci


def read_local_config(workdir: Path) -> dict[str, Any]:
    path = workdir / config.CONFIG_FILE
    if not path.is_file():
        raise config.ConfigError(f"{config.CONFIG_FILE} not found in the clone")
    _, raw = config.parse_text(path.read_text(encoding="utf-8"))
    return raw


def find_update_pr(gh: GitHub, repo: str) -> dict[str, Any] | None:
    owner = repo.split("/", 1)[0]
    pulls = gh.get(f"repos/{repo}/pulls", head=f"{owner}:{config.UPDATE_BRANCH}", state="open")
    return pulls[0] if pulls else None


def delete_update_branch(gh: GitHub, repo: str) -> bool:
    try:
        gh.delete(f"repos/{repo}/git/refs/heads/{config.UPDATE_BRANCH}")
    except GitHubError as e:
        if e.status in (404, 422):
            return False
        raise
    return True


def close_update_pr(gh: GitHub, repo: str) -> str:
    pull = find_update_pr(gh, repo)
    if pull:
        gh.post(f"repos/{repo}/issues/{pull['number']}/comments", {"body": NO_UPDATES_COMMENT})
        gh.patch(f"repos/{repo}/pulls/{pull['number']}", {"state": "closed"})
    delete_update_branch(gh, repo)
    return pull["html_url"] if pull else ""


def open_or_refresh_pr(gh: GitHub, repo: str, base: str, title: str, body: str) -> str:
    pull = find_update_pr(gh, repo)
    if pull:
        updated = gh.patch(f"repos/{repo}/pulls/{pull['number']}", {"title": title, "body": body})
        return (updated or pull)["html_url"]
    created = gh.post(
        f"repos/{repo}/pulls",
        {"title": title, "head": config.UPDATE_BRANCH, "base": base, "body": body},
    )
    return created["html_url"]


def pr_title(commit_message: str) -> str:
    lines = [line.strip() for line in commit_message.splitlines() if line.strip()]
    return lines[0] if lines else config.DEFAULT_AUTOUPDATE_COMMIT_MSG


def autoupdate(
    gh: GitHub,
    repo: str,
    *,
    force: bool = False,
    app_slug: str = "",
    push_token: str = "",
    sandbox: str = "none",
    image: str = "",
    docker: str = "docker",
    timeout: int = 900,
    now: datetime | None = None,
) -> AutoupdateResult:
    default_branch = gh.get(f"repos/{repo}")["default_branch"]
    ci = read_ci_config(gh, repo, default_branch)
    base = ci.autoupdate_branch or default_branch
    if base != default_branch:
        ci = read_ci_config(gh, repo, base)
    if not ci.autoupdate and not force:
        message = "scheduled autoupdate is turned off (ci.autoupdate: false); run it manually to update the hooks"
        return AutoupdateResult(False, "", base, (), message, skipped=True)
    if not force and not is_due(ci.autoupdate_schedule, now or utcnow()):
        message = f"autoupdate schedule is {ci.autoupdate_schedule}; not due today"
        return AutoupdateResult(False, "", base, (), message, skipped=True)

    pr_gh = dataclasses.replace(gh, token=push_token) if push_token else gh
    remote = gh.clone_url(repo)
    with tempfile.TemporaryDirectory(prefix="cropshare-autoupdate-") as tmp:
        root = Path(tmp).resolve()
        workdir = root / "repo"
        pre_commit_home = root / "pre-commit-home"
        pre_commit_home.mkdir()
        gitutil.fetch_checkout(
            workdir, remote, f"refs/heads/{base}", token=gh.token, server_url=gh.server_url, depth=1
        )
        before = read_local_config(workdir)
        code = run_pre_commit_autoupdate(
            workdir, pre_commit_home, sandbox=sandbox, image=image, docker=docker, timeout=timeout
        )
        try:
            after = read_local_config(workdir)
        except config.ConfigError as e:
            raise AutoupdateError(f"pre-commit autoupdate left an invalid configuration: {e}") from e
        changed = gitutil.has_tracked_changes(workdir)
        if code != 0 and not changed:
            raise AutoupdateError(f"pre-commit autoupdate failed with exit code {code}")
        if code != 0:
            ghactions.warning(
                f"pre-commit autoupdate exited with code {code}; proposing the updates it could make"
            )
        if not changed:
            closed = close_update_pr(pr_gh, repo)
            message = "hooks are up to date" + (f"; closed {closed}" if closed else "")
            return AutoupdateResult(False, "", base, (), message)

        updates = tuple(rev_updates(before, after))
        name, email = gh.bot_identity(app_slug)
        gitutil.commit(workdir, ci.autoupdate_commit_msg, name, email)
        gitutil.push(
            workdir,
            remote,
            f"HEAD:refs/heads/{config.UPDATE_BRANCH}",
            token=push_token or gh.token,
            server_url=gh.server_url,
            force=True,
        )

    body = render_body(list(updates), gh.server_url)
    pr_url = open_or_refresh_pr(pr_gh, repo, base, pr_title(ci.autoupdate_commit_msg), body)
    return AutoupdateResult(True, pr_url, base, updates, f"pushed {config.UPDATE_BRANCH}")


def summary_markdown(result: AutoupdateResult, server_url: str = "") -> str:
    lines = ["## Cropshare autoupdate", "", f"Base branch: `{result.base}`", ""]
    if result.updated:
        lines.append(f"Update pull request: {result.pr_url}")
        lines.append("")
        lines.extend(render_line(u, server_url) for u in result.updates)
    else:
        lines.append(result.message[:1].upper() + result.message[1:] + ".")
    return "\n".join(lines)


def main(args: argparse.Namespace) -> int:
    repo = ghactions.repository()
    if not repo:
        ghactions.error("GITHUB_REPOSITORY is not set")
        return 1
    gh = GitHub.from_env()
    force = args.force or ghactions.event_name() == "workflow_dispatch"
    try:
        result = autoupdate(
            gh,
            repo,
            force=force,
            app_slug=args.app_slug,
            push_token=ghactions.env("CROPSHARE_PUSH_TOKEN"),
            sandbox=args.sandbox,
            image=args.image,
            docker=args.docker,
            timeout=args.timeout,
        )
    except (config.ConfigError, AutoupdateError, GitHubError, gitutil.GitError) as e:
        ghactions.error(str(e))
        ghactions.add_summary(f"## Cropshare autoupdate\n\nFailed: {e}")
        ghactions.set_output("updated", False)
        ghactions.set_output("pr", "")
        return 1
    if result.skipped:
        ghactions.notice(result.message)
    else:
        print(result.message, flush=True)
    ghactions.add_summary(summary_markdown(result, gh.server_url))
    ghactions.set_output("updated", result.updated)
    ghactions.set_output("pr", result.pr_url)
    return 0
