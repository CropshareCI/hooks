from __future__ import annotations

import argparse
import urllib.parse
from typing import Any

from cropshare import autofix
from cropshare import config
from cropshare import ghactions
from cropshare import gitutil
from cropshare.github import GitHub
from cropshare.github import GitHubError

AUTHORISED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
COMMANDS = {
    f"{config.COMMAND_PREFIX} autofix": "autofix",
    f"{config.COMMAND_PREFIX} run": "run",
}


def parse_command(body: str) -> str:
    for line in body.splitlines():
        words = line.split()
        if words:
            return COMMANDS.get(" ".join(words).lower(), "")
    return ""


def is_authorised(comment: dict[str, Any], issue: dict[str, Any]) -> bool:
    if comment.get("author_association") in AUTHORISED_ASSOCIATIONS:
        return True
    commenter = (comment.get("user") or {}).get("login")
    opener = (issue.get("user") or {}).get("login")
    return bool(commenter) and commenter == opener


def workflow_runs(gh: GitHub, repo: str, workflow: str, head_sha: str) -> list[dict[str, Any]]:
    path = f"repos/{repo}/actions/workflows/{urllib.parse.quote(workflow, safe='')}/runs"
    runs = gh.get(path, head_sha=head_sha, per_page=100).get("workflow_runs") or []
    matching = [r for r in runs if r.get("head_sha") == head_sha]
    return sorted(matching, key=lambda r: (r.get("created_at") or "", r.get("id") or 0), reverse=True)


def _comment(gh: GitHub, repo: str, number: int, body: str) -> None:
    gh.post(f"repos/{repo}/issues/{number}/comments", {"body": body})


def _react(gh: GitHub, repo: str, comment_id: int) -> None:
    try:
        gh.post(f"repos/{repo}/issues/comments/{comment_id}/reactions", {"content": "+1"})
    except GitHubError as e:
        ghactions.warning(f"could not react to the comment: {e}")


def _this_run_url(gh: GitHub, repo: str) -> str:
    run_id = ghactions.env("GITHUB_RUN_ID")
    return f"{gh.server_url}/{repo}/actions/runs/{run_id}" if run_id else ""


def run_autofix(
    gh: GitHub,
    repo: str,
    number: int,
    head_sha: str,
    runs: list[dict[str, Any]],
    args: argparse.Namespace,
) -> tuple[int, str]:
    for run in runs:
        if run.get("status") != "completed":
            continue
        if autofix.find_artifact(gh, repo, run["id"]) is None:
            continue
        push_token_env = getattr(args, "push_token_env", "CROPSHARE_PUSH_TOKEN")
        try:
            result = autofix.apply(
                gh,
                repo,
                run_id=run["id"],
                expected_sha=head_sha,
                pr=number,
                force=True,
                app_slug=args.app_slug,
                push_token=ghactions.env(push_token_env) if push_token_env else "",
                retrigger=args.retrigger,
                run_url=run.get("html_url") or "",
            )
        except (autofix.AutofixError, GitHubError, gitutil.GitError) as e:
            ghactions.error(str(e))
            link = _this_run_url(gh, repo)
            details = f" See [the workflow run]({link})." if link else ""
            _comment(gh, repo, number, f"`cropshare autofix` failed.{details}")
            return 1, f"failed: {e}"
        if not result.pushed:
            _comment(gh, repo, number, f"`cropshare autofix` did not push: {result.message}")
        return 0, result.message
    _comment(gh, repo, number, f"`cropshare autofix`: nothing to fix for `{head_sha}`.")
    return 0, f"no completed run with a {config.AUTOFIX_ARTIFACT} artifact for {head_sha}"


def run_rerun(
    gh: GitHub,
    repo: str,
    number: int,
    head_sha: str,
    runs: list[dict[str, Any]],
    workflow: str,
) -> tuple[int, str]:
    if not runs:
        _comment(gh, repo, number, f"`cropshare run`: no `{workflow}` run found for `{head_sha}`.")
        return 0, f"no {workflow} run for {head_sha}"
    run = runs[0]
    try:
        gh.post(f"repos/{repo}/actions/runs/{run['id']}/rerun")
    except GitHubError as e:
        ghactions.error(str(e))
        _comment(gh, repo, number, f"`cropshare run`: could not re-run run {run['id']} ({e.status}).")
        return 1, f"re-run of {run['id']} failed"
    return 0, f"re-running run {run['id']}"


def main(args: argparse.Namespace) -> int:
    event = ghactions.event()
    issue = event.get("issue") or {}
    comment = event.get("comment") or {}
    command = ""
    if ghactions.event_name() == "issue_comment" and event.get("action") == "created" and issue.get("pull_request"):
        command = parse_command(comment.get("body") or "")
    if not command:
        ghactions.set_output("command", "")
        return 0
    login = (comment.get("user") or {}).get("login") or "unknown"
    if not is_authorised(comment, issue):
        ghactions.notice(f"ignoring `cropshare {command}` from {login}: not authorised")
        ghactions.set_output("command", "")
        return 0
    ghactions.set_output("command", command)
    gh = GitHub.from_env()
    repo = ghactions.repository()
    number = issue["number"]
    _react(gh, repo, comment["id"])
    try:
        pull = gh.get(f"repos/{repo}/pulls/{number}")
        if pull.get("state") != "open":
            message = f"pull request #{number} is not open"
            code = 0
        else:
            head_sha = (pull.get("head") or {}).get("sha") or ""
            runs = workflow_runs(gh, repo, args.workflow, head_sha)
            if command == "autofix":
                code, message = run_autofix(gh, repo, number, head_sha, runs, args)
            else:
                code, message = run_rerun(gh, repo, number, head_sha, runs, args.workflow)
    except GitHubError as e:
        ghactions.error(str(e))
        code, message = 1, f"failed: {e}"
    ghactions.add_summary(f"## Cropshare command\n\n`cropshare {command}` from {login} on #{number}: {message}")
    return code
