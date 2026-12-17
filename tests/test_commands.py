from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pytest

from cropshare import commands
from cropshare import github
from tests.fakegithub import FakeGitHub

REPO = "owner/repo"
PR = 7
HEAD = "a" * 40
BASE = "b" * 40
COMMENT_ID = 55


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("CROPSHARE_PUSH_TOKEN", "CROPSHARE_TOKEN", "GITHUB_TOKEN", "GITHUB_RUN_ID"):
        monkeypatch.delenv(name, raising=False)


def comment_event(
    body: str,
    *,
    association: str = "MEMBER",
    login: str = "maintainer",
    opener: str = "ada",
    action: str = "created",
    pull_request: bool = True,
) -> dict[str, Any]:
    issue: dict[str, Any] = {"number": PR, "user": {"login": opener}}
    if pull_request:
        issue["pull_request"] = {"url": f"https://api.github.test/repos/{REPO}/pulls/{PR}"}
    return {
        "action": action,
        "issue": issue,
        "comment": {"id": COMMENT_ID, "body": body, "author_association": association, "user": {"login": login}},
    }


def configure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake: FakeGitHub,
    event: dict[str, Any],
    *,
    server_url: str = "https://github.test",
) -> Path:
    path = tmp_path / "event.json"
    path.write_text(json.dumps(event))
    outputs = tmp_path / "outputs"
    outputs.write_text("")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    monkeypatch.setenv("GITHUB_EVENT_NAME", "issue_comment")
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_API_URL", fake.api_url)
    monkeypatch.setenv("GITHUB_SERVER_URL", server_url)
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    monkeypatch.setenv("CROPSHARE_TOKEN", "api-token")
    monkeypatch.setattr(github, "urllib_transport", fake)
    return outputs


def command_args(**overrides: Any) -> argparse.Namespace:
    return argparse.Namespace(**{"workflow": "cropshare.yml", "app_slug": "", "retrigger": "never", **overrides})


def read_outputs(path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def pull_fake(state: str = "open") -> FakeGitHub:
    fake = FakeGitHub()
    fake.add_pull(
        REPO,
        PR,
        {"state": state, "head": {"sha": HEAD, "ref": "feature", "repo": {"full_name": REPO}}, "base": {"sha": BASE}},
    )
    fake.accept_writes(REPO)
    return fake


def comments(fake: FakeGitHub) -> list[str]:
    return [c.json["body"] for c in fake.requests("POST", f"repos/{REPO}/issues/{{number}}/comments")]


@pytest.mark.parametrize(
    "body, expected",
    [
        ("cropshare autofix", "autofix"),
        ("\n  \n  Cropshare   AUTOFIX  \nthanks", "autofix"),
        ("CROPSHARE RUN", "run"),
        ("please cropshare autofix", ""),
        ("cropshare autofix now", ""),
        ("lgtm\ncropshare autofix", ""),
        ("", ""),
    ],
)
def test_parse_command(body: str, expected: str) -> None:
    assert commands.parse_command(body) == expected


@pytest.mark.parametrize(
    "event",
    [
        comment_event("cropshare autofix", association="NONE", login="mallory"),
        comment_event("cropshare autofix", association="CONTRIBUTOR", login="mallory"),
        comment_event("cropshare run", association="FIRST_TIME_CONTRIBUTOR", login="mallory"),
    ],
)
def test_unauthorised_commenter_is_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, event: dict[str, Any]) -> None:
    fake = pull_fake()
    outputs = configure(tmp_path, monkeypatch, fake, event)
    assert commands.main(command_args()) == 0
    assert fake.calls == []
    assert read_outputs(outputs) == {"command": ""}


@pytest.mark.parametrize(
    "event",
    [
        comment_event("looks good to me"),
        comment_event("cropshare autofix", action="edited"),
        comment_event("cropshare autofix", pull_request=False),
    ],
)
def test_non_command_is_a_no_op(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, event: dict[str, Any]) -> None:
    fake = pull_fake()
    outputs = configure(tmp_path, monkeypatch, fake, event)
    assert commands.main(command_args()) == 0
    assert fake.calls == []
    assert read_outputs(outputs) == {"command": ""}


def test_closed_pull_request_is_ignored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake(state="closed")
    fake.add_run(REPO, 600, HEAD)
    configure(tmp_path, monkeypatch, fake, comment_event("cropshare run"))
    assert commands.main(command_args()) == 0
    assert fake.requests("POST", f"repos/{REPO}/actions/runs/{{id}}/rerun") == []


def test_run_reruns_latest_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    fake.add_run(REPO, 600, HEAD)
    fake.add_run(REPO, 601, HEAD, conclusion="success")
    fake.add_run(REPO, 602, "b" * 40)
    outputs = configure(tmp_path, monkeypatch, fake, comment_event("cropshare run"))
    assert commands.main(command_args()) == 0
    reruns = fake.requests("POST", f"repos/{REPO}/actions/runs/{{id}}/rerun")
    assert [c.path for c in reruns] == [f"repos/{REPO}/actions/runs/601/rerun"]
    assert len(fake.requests("POST", f"repos/{REPO}/issues/comments/{COMMENT_ID}/reactions")) == 1
    assert comments(fake) == []
    assert read_outputs(outputs) == {"command": "run"}


def test_run_with_custom_workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    fake.add_run(REPO, 700, HEAD, workflow="checks.yml")
    configure(tmp_path, monkeypatch, fake, comment_event("cropshare run"))
    assert commands.main(command_args(workflow="checks.yml")) == 0
    reruns = fake.requests("POST", f"repos/{REPO}/actions/runs/{{id}}/rerun")
    assert [c.path for c in reruns] == [f"repos/{REPO}/actions/runs/700/rerun"]


def test_run_without_runs_comments(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    fake.add_run(REPO, 602, "b" * 40)
    configure(tmp_path, monkeypatch, fake, comment_event("cropshare run"))
    assert commands.main(command_args()) == 0
    assert fake.requests("POST", f"repos/{REPO}/actions/runs/{{id}}/rerun") == []
    assert len(comments(fake)) == 1


def test_run_rerun_failure_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    fake.add_run(REPO, 600, HEAD, status="in_progress")
    fake.route("POST", f"repos/{REPO}/actions/runs/600/rerun", {"message": "already running"}, status=403)
    configure(tmp_path, monkeypatch, fake, comment_event("cropshare run"))
    assert commands.main(command_args()) == 1
    assert "could not re-run" in comments(fake)[0]


def test_reaction_failure_does_not_stop_the_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    fake.add_run(REPO, 600, HEAD)
    fake.route("POST", f"repos/{REPO}/issues/comments/{COMMENT_ID}/reactions", {"message": "nope"}, status=403)
    configure(tmp_path, monkeypatch, fake, comment_event("cropshare run"))
    assert commands.main(command_args()) == 0
    assert len(fake.requests("POST", f"repos/{REPO}/actions/runs/{{id}}/rerun")) == 1


def test_run_finds_check_by_referenced_workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    fake.add_run(REPO, 810, HEAD, workflow="lint.yml", referenced_workflows=[])
    fake.add_run(REPO, 800, HEAD, workflow="renamed-check.yml")
    configure(tmp_path, monkeypatch, fake, comment_event("cropshare run"))
    assert commands.main(command_args(workflow="")) == 0
    reruns = fake.requests("POST", f"repos/{REPO}/actions/runs/{{id}}/rerun")
    assert [c.path for c in reruns] == [f"repos/{REPO}/actions/runs/800/rerun"]
    assert fake.requests("GET", f"repos/{REPO}/actions/workflows/{{workflow}}/runs") == []


def test_run_skips_runs_held_for_approval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    fake.add_run(REPO, 820, HEAD, workflow="renamed-check.yml", conclusion="success")
    fake.add_run(REPO, 830, HEAD, workflow="renamed-check.yml", conclusion="action_required")
    configure(tmp_path, monkeypatch, fake, comment_event("cropshare run"))
    assert commands.main(command_args(workflow="")) == 0
    reruns = fake.requests("POST", f"repos/{REPO}/actions/runs/{{id}}/rerun")
    assert [c.path for c in reruns] == [f"repos/{REPO}/actions/runs/820/rerun"]


def test_autofix_hands_the_pull_request_to_the_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    outputs = configure(tmp_path, monkeypatch, fake, comment_event("cropshare autofix"))
    assert commands.main(command_args()) == 0
    assert read_outputs(outputs) == {"command": "autofix", "pr": str(PR), "head_sha": HEAD, "base_sha": BASE}
    assert len(fake.requests("POST", f"repos/{REPO}/issues/comments/{COMMENT_ID}/reactions")) == 1
    assert fake.requests("GET", f"repos/{REPO}/actions/runs") == []
    assert comments(fake) == []


def test_pull_request_opener_is_authorised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    event = comment_event("cropshare autofix", association="NONE", login="ada", opener="ada")
    outputs = configure(tmp_path, monkeypatch, fake, event)
    assert commands.main(command_args()) == 0
    assert read_outputs(outputs)["command"] == "autofix"


def workflow_run_event(head_repo: str, conclusion: str = "failure", event: str = "pull_request") -> dict[str, Any]:
    return {
        "action": "completed",
        "workflow_run": {
            "id": 900,
            "event": event,
            "conclusion": conclusion,
            "head_sha": HEAD,
            "head_branch": "feature",
            "head_repository": {"full_name": head_repo},
        },
    }


def fork_pull_fake() -> FakeGitHub:
    fake = FakeGitHub()
    pull = {
        "number": PR,
        "head": {"sha": HEAD, "ref": "feature", "repo": {"full_name": "contributor/repo"}},
        "base": {"sha": BASE},
    }
    fake.route("GET", f"repos/{REPO}/pulls", [])
    fake.route("GET", f"repos/{REPO}/pulls", [pull], query={"head": "contributor:feature"})
    return fake


def run_fork(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: FakeGitHub, event: dict[str, Any]) -> dict[str, str]:
    outputs = configure(tmp_path, monkeypatch, fake, event)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_run")
    assert commands.fork_main(argparse.Namespace()) == 0
    return read_outputs(outputs)


def test_fork_check_failure_is_resolved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    values = run_fork(tmp_path, monkeypatch, fork_pull_fake(), workflow_run_event("contributor/repo"))
    assert values == {"pr": str(PR), "head_sha": HEAD, "base_sha": BASE}


@pytest.mark.parametrize(
    "event",
    [
        workflow_run_event(REPO),
        workflow_run_event("contributor/repo", conclusion="cancelled"),
        workflow_run_event("contributor/repo", event="push"),
        workflow_run_event("someone-else/repo"),
    ],
)
def test_fork_resolution_ignores_other_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, event: dict[str, Any]) -> None:
    values = run_fork(tmp_path, monkeypatch, fork_pull_fake(), event)
    assert values == {"pr": "", "head_sha": "", "base_sha": ""}


def test_passing_fork_check_gets_a_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = fork_pull_fake()
    fake.accept_writes(REPO)
    values = run_fork(tmp_path, monkeypatch, fake, workflow_run_event("contributor/repo", conclusion="success"))
    assert values == {"pr": "", "head_sha": "", "base_sha": ""}
    posted = [(c.params["sha"], c.json["state"]) for c in fake.requests("POST", f"repos/{REPO}/statuses/{{sha}}")]
    assert posted == [(HEAD, "success")]


def run_pull_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: FakeGitHub, number: int) -> tuple[int, dict[str, str]]:
    outputs = configure(tmp_path, monkeypatch, fake, {})
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    code = commands.pull_request_main(argparse.Namespace(pr=number))
    return code, read_outputs(outputs)


def test_manual_autofix_resolves_an_open_pull_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, values = run_pull_request(tmp_path, monkeypatch, pull_fake(), PR)
    assert code == 0
    assert values == {"pr": str(PR), "head_sha": HEAD, "base_sha": BASE}


@pytest.mark.parametrize("number", [0, PR])
def test_manual_autofix_rejects_missing_or_closed_pull_requests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, number: int) -> None:
    code, values = run_pull_request(tmp_path, monkeypatch, pull_fake(state="closed"), number)
    assert code == 1
    assert values == {"pr": "", "head_sha": "", "base_sha": ""}


def test_manual_autofix_reports_unknown_pull_requests(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, values = run_pull_request(tmp_path, monkeypatch, pull_fake(), PR + 1)
    assert code == 1
    assert values["pr"] == ""
