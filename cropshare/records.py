from __future__ import annotations

import argparse
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime
from datetime import timedelta
from datetime import timezone
from typing import Any

from cropshare import autofix
from cropshare import config
from cropshare import ghactions
from cropshare import gitutil
from cropshare.github import GitHub
from cropshare.github import GitHubError

MARKER = "<!-- cropshare-rewrite-record {sha} -->"
DEFAULT_RECORD_DAYS = 30
_REF = re.compile(r"refs/cropshare/audit/pr-(\d+)/([0-9a-f]{40}|[0-9a-f]{64})")
_TRAILER = re.compile(r"^Cropshare-([A-Za-z-]+): (.+)$", re.MULTILINE)


@dataclass(frozen=True)
class Record:
    ref: str
    sha: str
    pr: int
    old_head: str


def _auth(gh: GitHub) -> tuple[str, ...]:
    return gitutil.auth_args(gh.token, gh.server_url)


def list_records(gh: GitHub, repo: str, number: int = 0) -> list[Record]:
    pattern = f"{autofix.AUDIT_REF_PREFIX}/pr-{number}/*" if number else f"{autofix.AUDIT_REF_PREFIX}/*"
    with tempfile.TemporaryDirectory(prefix="cropshare-records-") as tmp:
        listing = gitutil.git(*_auth(gh), "ls-remote", gh.clone_url(repo), pattern, cwd=tmp).stdout.decode()
    records = []
    for line in listing.splitlines():
        sha, _, ref = line.partition("\t")
        match = _REF.fullmatch(ref.strip())
        if match and (not number or int(match.group(1)) == number):
            records.append(Record(ref.strip(), sha.strip(), int(match.group(1)), match.group(2)))
    return records


def read_trailers(gh: GitHub, repo: str, record: Record) -> dict[str, str]:
    with tempfile.TemporaryDirectory(prefix="cropshare-record-") as tmp:
        gitutil.init(tmp)
        gitutil.git(*_auth(gh), "fetch", "--quiet", "--depth=1", gh.clone_url(repo), record.ref, cwd=tmp)
        message = gitutil.output("log", "-1", "--format=%B", "FETCH_HEAD", cwd=tmp)
    return {key.lower(): value.strip() for key, value in _TRAILER.findall(message)}


def delete_record(gh: GitHub, repo: str, record: Record) -> None:
    with tempfile.TemporaryDirectory(prefix="cropshare-prune-") as tmp:
        gitutil.init(tmp)
        gitutil.git(*_auth(gh), "push", "--quiet", gh.clone_url(repo), f":{record.ref}", cwd=tmp)


def record_days(gh: GitHub, repo: str) -> int:
    try:
        branch = gh.get(f"repos/{repo}")["default_branch"]
        text = gh.file_at(repo, config.CONFIG_FILE, branch)
    except GitHubError as e:
        ghactions.warning(f"could not read the default branch configuration: {e}")
        return DEFAULT_RECORD_DAYS
    if text is None:
        return DEFAULT_RECORD_DAYS
    try:
        ci, _ = config.parse_text(text)
    except config.ConfigError as e:
        ghactions.warning(str(e))
        return DEFAULT_RECORD_DAYS
    return ci.history_rewrite_record_days


def retention(days: int) -> str:
    if days == 0:
        return "until the first weekly clean-up after this pull request closes"
    return f"until this pull request has been closed for {days} day{'s' if days != 1 else ''}"


def notice_body(gh: GitHub, repo: str, record: Record, trailers: dict[str, str], days: int) -> str:
    commits = trailers.get("commits", "the")
    new_head = trailers.get("new-head", "")
    commit_url = f"{gh.server_url}/{repo}/commit/{record.sha}"
    archive_url = f"{gh.server_url}/{repo}/blob/{record.sha}/{autofix.audit_path(record.old_head)}"
    lines = [
        MARKER.format(sha=record.sha),
        "**Cropshare rewrote the history of this pull request.**",
        "",
        f"{commits} commit(s) were rewritten so files matching `history_rewrite` are clean in every commit.",
        "",
        "| | Head |",
        "| --- | --- |",
        f"| Before | `{record.old_head[:12]}` |",
    ]
    if new_head:
        lines.append(f"| After | `{new_head[:12]}` |")
    lines += [
        "",
        f"The fix that was applied is kept in [`{record.sha[:12]}`]({commit_url}) ([archive]({archive_url})) "
        f"under `{record.ref}`, outside every branch, {retention(days)}.",
        "",
        "If you have this branch checked out, reset it to the rewritten one with "
        "`git fetch && git reset --hard @{u}` (this drops local commits you have not pushed).",
        "",
        "The rewrite cleans the branch history; it does not erase data from GitHub. The original commits "
        "stay reachable by sha until GitHub removes unreachable objects.",
    ]
    return "\n".join(lines)


def post_notices(gh: GitHub, repo: str, number: int) -> int:
    records = list_records(gh, repo, number)
    if not records:
        return 0
    existing = "\n".join(c.get("body") or "" for c in gh.paginate(f"repos/{repo}/issues/{number}/comments"))
    days = record_days(gh, repo)
    posted = 0
    for record in records:
        if MARKER.format(sha=record.sha) in existing:
            continue
        body = notice_body(gh, repo, record, read_trailers(gh, repo, record), days)
        gh.post(f"repos/{repo}/issues/{number}/comments", {"body": body})
        posted += 1
    return posted


def _closed_at(pull: dict[str, Any]) -> datetime | None:
    stamp = pull.get("closed_at")
    if not stamp:
        return None
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def expired(pull: dict[str, Any] | None, days: int, now: datetime) -> bool:
    if pull is None:
        return True
    if pull.get("state") == "open":
        return False
    closed = _closed_at(pull)
    return closed is None or now - closed >= timedelta(days=days)


def prune(gh: GitHub, repo: str, now: datetime | None = None) -> tuple[int, int]:
    now = now or datetime.now(timezone.utc)
    days = record_days(gh, repo)
    deleted = kept = 0
    pulls: dict[int, dict[str, Any] | None] = {}
    for record in list_records(gh, repo):
        if record.pr not in pulls:
            try:
                pulls[record.pr] = gh.get(f"repos/{repo}/pulls/{record.pr}")
            except GitHubError as e:
                if e.status != 404:
                    raise
                pulls[record.pr] = None
        if expired(pulls[record.pr], days, now):
            delete_record(gh, repo, record)
            deleted += 1
        else:
            kept += 1
    return deleted, kept


def _pull_number(args: argparse.Namespace) -> int:
    if args.pr:
        return args.pr
    run = ghactions.event().get("workflow_run") or {}
    pulls = run.get("pull_requests") or []
    return int(pulls[0].get("number") or 0) if pulls else 0


def notice_main(args: argparse.Namespace) -> int:
    number = _pull_number(args)
    if not number:
        ghactions.notice("no pull request to comment on")
        return 0
    gh = GitHub.from_env()
    repo = ghactions.repository()
    try:
        posted = post_notices(gh, repo, number)
    except (GitHubError, gitutil.GitError) as e:
        ghactions.warning(f"could not post the history rewrite notice: {e}")
        return 0
    ghactions.set_output("posted", posted)
    if posted:
        ghactions.add_summary(f"## Cropshare notice\n\nPosted {posted} history rewrite notice(s) on #{number}.")
    return 0


def prune_main(args: argparse.Namespace) -> int:
    gh = GitHub.from_env()
    repo = ghactions.repository()
    try:
        deleted, kept = prune(gh, repo)
    except (GitHubError, gitutil.GitError) as e:
        ghactions.error(f"pruning history rewrite records failed: {e}")
        return 1
    ghactions.set_output("deleted", deleted)
    ghactions.add_summary(
        f"## Cropshare records\n\nDeleted {deleted} expired history rewrite record(s), kept {kept}."
    )
    return 0
