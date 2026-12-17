from __future__ import annotations

import argparse
import urllib.parse
from typing import Any

from cropshare import autofix
from cropshare import config
from cropshare import ghactions
from cropshare.github import GitHub
from cropshare.github import GitHubError

AUTHORISED_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
CHECK_WORKFLOW = "cropshareci/hooks/.github/workflows/check.yml"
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


def calls_check_workflow(run: dict[str, Any]) -> bool:
    return any(
        (reference.get("path") or "").split("@", 1)[0] == CHECK_WORKFLOW
        for reference in run.get("referenced_workflows") or []
    )


def workflow_runs(gh: GitHub, repo: str, workflow: str, head_sha: str) -> list[dict[str, Any]]:
    if workflow:
        path = f"repos/{repo}/actions/workflows/{urllib.parse.quote(workflow, safe='')}/runs"
        runs = gh.get(path, head_sha=head_sha, per_page=100).get("workflow_runs") or []
    else:
        runs = gh.get(f"repos/{repo}/actions/runs", head_sha=head_sha, per_page=100).get("workflow_runs") or []
        runs = [r for r in runs if calls_check_workflow(r)]
    matching = [r for r in runs if r.get("head_sha") == head_sha]
    return sorted(matching, key=lambda r: (r.get("created_at") or "", r.get("id") or 0), reverse=True)


def _comment(gh: GitHub, repo: str, number: int, body: str) -> None:
    gh.post(f"repos/{repo}/issues/{number}/comments", {"body": body})


def _react(gh: GitHub, repo: str, comment_id: int) -> None:
    try:
        gh.post(f"repos/{repo}/issues/comments/{comment_id}/reactions", {"content": "+1"})
    except GitHubError as e:
        ghactions.warning(f"could not react to the comment: {e}")


def autofix_outputs(pull: dict[str, Any]) -> tuple[int, str]:
    head_sha = (pull.get("head") or {}).get("sha") or ""
    base_sha = (pull.get("base") or {}).get("sha") or ""
    ghactions.set_output("pr", pull.get("number") or "")
    ghactions.set_output("head_sha", head_sha)
    ghactions.set_output("base_sha", base_sha)
    return 0, f"running the check with autofix forced for {head_sha}"


def run_rerun(
    gh: GitHub,
    repo: str,
    number: int,
    head_sha: str,
    runs: list[dict[str, Any]],
    workflow: str,
) -> tuple[int, str]:
    label = f"`{workflow}`" if workflow else "check"
    rerunnable = [r for r in runs if r.get("conclusion") != "action_required"]
    if not rerunnable:
        _comment(gh, repo, number, f"`cropshare run`: no {label} run found for `{head_sha}`.")
        return 0, f"no {label} run for {head_sha}"
    run = rerunnable[0]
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
            if command == "autofix":
                code, message = autofix_outputs({"number": number, **pull})
            else:
                runs = workflow_runs(gh, repo, args.workflow, head_sha)
                code, message = run_rerun(gh, repo, number, head_sha, runs, args.workflow)
    except GitHubError as e:
        ghactions.error(str(e))
        code, message = 1, f"failed: {e}"
    ghactions.add_summary(f"## Cropshare command\n\n`cropshare {command}` from {login} on #{number}: {message}")
    return code


def find_fork_pull(gh: GitHub, repo: str, run: dict[str, Any]) -> dict[str, Any] | None:
    head_repo = (run.get("head_repository") or {}).get("full_name") or ""
    owner = head_repo.split("/", 1)[0]
    branch = run.get("head_branch") or ""
    if not owner or not branch:
        return None
    pulls = gh.get(f"repos/{repo}/pulls", state="open", head=f"{owner}:{branch}", per_page=100) or []
    for pull in pulls:
        head = pull.get("head") or {}
        if head.get("sha") == run.get("head_sha") and ((head.get("repo") or {}).get("full_name") or "") == head_repo:
            return pull
    return None


def fork_main(args: argparse.Namespace) -> int:
    run = ghactions.event().get("workflow_run") or {}
    repo = ghactions.repository()
    head_repo = (run.get("head_repository") or {}).get("full_name") or ""
    for name in ("pr", "head_sha", "base_sha"):
        ghactions.set_output(name, "")
    if ghactions.event_name() != "workflow_run" or run.get("event") != "pull_request":
        ghactions.notice("not a completed pull request check")
        return 0
    if not head_repo or head_repo.lower() == repo.lower():
        ghactions.notice("same-repository pull requests are fixed inside the check run")
        return 0
    gh = GitHub.from_env()
    if run.get("conclusion") == "success":
        head_sha = run.get("head_sha") or ""
        autofix.post_status(gh, repo, head_sha, "success", "pre-commit hooks passed", run.get("html_url") or "")
        ghactions.notice(f"posted {autofix.STATUS_CONTEXT} success for the fork check at {head_sha}")
        return 0
    if run.get("conclusion") != "failure":
        ghactions.notice(f"the fork check concluded {run.get('conclusion') or 'unknown'}; nothing to fix")
        return 0
    pull = find_fork_pull(gh, repo, run)
    if pull is None:
        ghactions.notice(f"no open pull request from {head_repo} at {run.get('head_sha')}")
        return 0
    autofix_outputs(pull)
    ghactions.add_summary(
        f"## Cropshare fork autofix\n\nRe-running the check for #{pull.get('number')} from {head_repo} with write access."
    )
    return 0


def pull_request_main(args: argparse.Namespace) -> int:
    for name in ("pr", "head_sha", "base_sha"):
        ghactions.set_output(name, "")
    if args.pr <= 0:
        ghactions.error("--pr must be a pull request number")
        return 1
    gh = GitHub.from_env()
    repo = ghactions.repository()
    try:
        pull = gh.get(f"repos/{repo}/pulls/{args.pr}")
    except GitHubError as e:
        ghactions.error(f"pull request #{args.pr}: {e}")
        return 1
    if pull.get("state") != "open":
        ghactions.error(f"pull request #{args.pr} is not open")
        return 1
    autofix_outputs({"number": args.pr, **pull})
    ghactions.add_summary(
        f"## Cropshare manual autofix\n\nRunning the check for #{args.pr} at "
        f"`{(pull.get('head') or {}).get('sha', '')[:12]}` with autofix forced."
    )
    return 0
