from __future__ import annotations

import argparse
import json
from datetime import datetime
from datetime import timezone
from pathlib import Path

import pytest

from cropshare import autofix
from cropshare import config
from cropshare import github
from cropshare import records
from tests.fakegithub import FakeGitHub
from tests.fakegithub import GitServer
from tests.fakegithub import git

REPO = "owner/repo"
BOT = ("cropshare[bot]", "1+cropshare[bot]@users.noreply.github.com")
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def isolated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("CROPSHARE_TOKEN", "GITHUB_TOKEN", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)


def setup(tmp_path: Path, config_text: str = "repos: []\n") -> tuple[GitServer, FakeGitHub, github.GitHub, Path]:
    server = GitServer(tmp_path / "server")
    server.create(REPO)
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "--quiet")
    fake = FakeGitHub()
    fake.route("GET", f"repos/{REPO}", {"default_branch": "main"})
    fake.add_file(REPO, config.CONFIG_FILE, config_text, ref="main")
    fake.accept_writes(REPO)
    fake.route("GET", f"repos/{REPO}/issues/{{number}}/comments", [])
    return server, fake, fake.client(server_url=server.url), work


def add_record(gh: github.GitHub, work: Path, number: int, old_head: str, new_head: str) -> str:
    return autofix.record_audit(
        gh,
        work,
        REPO,
        number=number,
        old_head=old_head,
        new_head=new_head,
        commits=2,
        archive=b"archive-" + old_head.encode(),
        bot=BOT,
    )


def refs(server: GitServer) -> list[str]:
    return git(server.path(REPO), "for-each-ref", "--format=%(refname)", "refs/cropshare").splitlines()


def test_records_are_listed_with_their_pull_request(tmp_path: Path) -> None:
    server, fake, gh, work = setup(tmp_path)
    first = add_record(gh, work, 4, "a" * 40, "b" * 40)
    second = add_record(gh, work, 9, "c" * 40, "d" * 40)
    listed = records.list_records(gh, REPO)
    assert {(r.pr, r.old_head, r.sha) for r in listed} == {(4, "a" * 40, first), (9, "c" * 40, second)}
    assert [r.pr for r in records.list_records(gh, REPO, 9)] == [9]
    trailers = records.read_trailers(gh, REPO, records.list_records(gh, REPO, 4)[0])
    assert trailers == {"pull-request": "4", "old-head": "a" * 40, "new-head": "b" * 40, "commits": "2"}


def test_notice_is_posted_once_per_record(tmp_path: Path) -> None:
    server, fake, gh, work = setup(tmp_path, "ci:\n  history_rewrite_record_days: 14\nrepos: []\n")
    record = add_record(gh, work, 4, "a" * 40, "b" * 40)
    assert records.post_notices(gh, REPO, 4) == 1
    [call] = fake.requests("POST", f"repos/{REPO}/issues/{{number}}/comments")
    body = call.json["body"]
    assert call.params["number"] == "4"
    assert body.startswith(f"<!-- cropshare-rewrite-record {record} -->")
    assert "2 commit(s) were rewritten" in body
    assert f"| Before | `{'a' * 12}` |" in body and f"| After | `{'b' * 12}` |" in body
    assert f"/commit/{record})" in body
    assert f"/blob/{record}/.cropshare/autofix-{'a' * 12}.zip" in body
    assert "until this pull request has been closed for 14 days." in body
    assert "does not erase data from GitHub" in body
    fake.route("GET", f"repos/{REPO}/issues/{{number}}/comments", [{"body": body}])
    assert records.post_notices(gh, REPO, 4) == 0


def test_notice_without_records_posts_nothing(tmp_path: Path) -> None:
    server, fake, gh, work = setup(tmp_path)
    assert records.post_notices(gh, REPO, 4) == 0
    assert fake.requests("POST", f"repos/{REPO}/issues/{{number}}/comments") == []


@pytest.mark.parametrize(
    ("pull", "days", "expected"),
    [
        (None, 30, True),
        ({"state": "open"}, 0, False),
        ({"state": "closed", "closed_at": "2026-11-01T00:00:00Z"}, 30, True),
        ({"state": "closed", "closed_at": "2026-12-10T00:00:00Z"}, 30, False),
        ({"state": "closed", "closed_at": "2026-12-16T11:00:00Z"}, 0, True),
        ({"state": "closed"}, 30, True),
    ],
)
def test_expiry(pull, days, expected) -> None:
    assert records.expired(pull, days, NOW) is expected


def test_prune_deletes_only_expired_records(tmp_path: Path) -> None:
    server, fake, gh, work = setup(tmp_path, "ci:\n  history_rewrite_record_days: 30\nrepos: []\n")
    add_record(gh, work, 1, "1" * 40, "a" * 40)
    add_record(gh, work, 2, "2" * 40, "b" * 40)
    add_record(gh, work, 3, "3" * 40, "c" * 40)
    add_record(gh, work, 4, "4" * 40, "d" * 40)
    fake.add_pull(REPO, 1, {"state": "open"})
    fake.add_pull(REPO, 2, {"state": "closed", "closed_at": "2026-12-01T00:00:00Z"})
    fake.add_pull(REPO, 3, {"state": "closed", "closed_at": "2026-10-01T00:00:00Z"})
    assert records.prune(gh, REPO, NOW) == (2, 2)
    assert refs(server) == [
        f"refs/cropshare/audit/pr-1/{'1' * 40}",
        f"refs/cropshare/audit/pr-2/{'2' * 40}",
    ]


def configure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: FakeGitHub, server: GitServer, event: dict) -> Path:
    path = tmp_path / "event.json"
    path.write_text(json.dumps(event))
    outputs = tmp_path / "outputs"
    outputs.write_text("")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_run")
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_API_URL", fake.api_url)
    monkeypatch.setenv("GITHUB_SERVER_URL", server.url)
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    monkeypatch.setenv("CROPSHARE_TOKEN", "api-token")
    monkeypatch.setattr(github, "urllib_transport", fake)
    return outputs


def test_notice_main_takes_the_pull_request_from_the_event(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    server, fake, gh, work = setup(tmp_path)
    add_record(gh, work, 4, "a" * 40, "b" * 40)
    event = {"workflow_run": {"pull_requests": [{"number": 4}]}}
    outputs = configure(tmp_path, monkeypatch, fake, server, event)
    assert records.notice_main(argparse.Namespace(pr=0)) == 0
    assert "posted=1" in outputs.read_text()


def test_notice_main_failure_is_only_a_warning(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    server, fake, gh, work = setup(tmp_path)
    add_record(gh, work, 4, "a" * 40, "b" * 40)
    fake.route("POST", f"repos/{REPO}/issues/{{number}}/comments", {"message": "nope"}, status=403)
    configure(tmp_path, monkeypatch, fake, server, {})
    assert records.notice_main(argparse.Namespace(pr=4)) == 0
    assert "::warning::" in capsys.readouterr().out


def test_prune_main_reports_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    server, fake, gh, work = setup(tmp_path, "ci:\n  history_rewrite_record_days: 0\nrepos: []\n")
    add_record(gh, work, 2, "2" * 40, "b" * 40)
    fake.add_pull(REPO, 2, {"state": "closed", "closed_at": "2026-12-01T00:00:00Z"})
    outputs = configure(tmp_path, monkeypatch, fake, server, {})
    assert records.prune_main(argparse.Namespace()) == 0
    assert "deleted=1" in outputs.read_text()
    assert refs(server) == []


@pytest.mark.parametrize(
    ("days", "text"),
    [
        (0, "until the first weekly clean-up after this pull request closes"),
        (1, "until this pull request has been closed for 1 day"),
        (30, "until this pull request has been closed for 30 days"),
    ],
)
def test_retention_wording(days: int, text: str) -> None:
    assert records.retention(days) == text
