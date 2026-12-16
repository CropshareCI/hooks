from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pytest

from cropshare import autofix
from cropshare import commands
from cropshare import github
from tests.fakegithub import FakeGitHub
from tests.fakegithub import make_zip
from tests.test_autofix import make_scenario

REPO = "owner/repo"
PR = 7
HEAD = "a" * 40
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
    fake.add_pull(REPO, PR, {"state": state, "head": {"sha": HEAD, "ref": "feature", "repo": {"full_name": REPO}}})
    fake.accept_writes(REPO)
    return fake


def comments(fake: FakeGitHub) -> list[str]:
    return [c.json["body"] for c in fake.requests("POST", f"repos/{REPO}/issues/{{number}}/comments")]


class ApplyRecorder:
    def __init__(self, result: autofix.AutofixResult | Exception) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []

    def __call__(self, gh: Any, repo: str, **kwargs: Any) -> autofix.AutofixResult:
        self.calls.append({"repo": repo, **kwargs})
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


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


def test_autofix_uses_latest_completed_run_with_artifact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    fake.add_run(REPO, 600, HEAD)
    fake.add_artifact(REPO, 600, b"zip")
    fake.add_run(REPO, 601, HEAD)
    fake.add_run(REPO, 602, HEAD, status="in_progress", conclusion=None)
    fake.add_artifact(REPO, 602, b"zip")
    fake.add_run(REPO, 603, "b" * 40)
    fake.add_artifact(REPO, 603, b"zip")
    recorder = ApplyRecorder(autofix.AutofixResult(True, "c" * 40, False, "pushed"))
    monkeypatch.setattr(autofix, "apply", recorder)
    monkeypatch.setenv("CROPSHARE_PUSH_TOKEN", "push-token")
    outputs = configure(tmp_path, monkeypatch, fake, comment_event("cropshare autofix"))
    assert commands.main(command_args(app_slug="fixer", retrigger="always")) == 0
    assert recorder.calls == [
        {
            "repo": REPO,
            "run_id": 600,
            "expected_sha": HEAD,
            "pr": PR,
            "force": True,
            "app_slug": "fixer",
            "push_token": "push-token",
            "retrigger": "always",
            "run_url": f"https://github.test/{REPO}/actions/runs/600",
        }
    ]
    reactions = fake.requests("POST", f"repos/{REPO}/issues/comments/{COMMENT_ID}/reactions")
    assert [c.json for c in reactions] == [{"content": "+1"}]
    runs_calls = fake.requests("GET", f"repos/{REPO}/actions/workflows/cropshare.yml/runs")
    assert [c.query["head_sha"] for c in runs_calls] == [HEAD]
    assert comments(fake) == []
    assert read_outputs(outputs) == {"command": "autofix"}


def test_pull_request_opener_is_authorised(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    fake.add_run(REPO, 600, HEAD)
    fake.add_artifact(REPO, 600, b"zip")
    recorder = ApplyRecorder(autofix.AutofixResult(True, "c" * 40, False, "pushed"))
    monkeypatch.setattr(autofix, "apply", recorder)
    event = comment_event("cropshare autofix", association="NONE", login="ada", opener="ada")
    configure(tmp_path, monkeypatch, fake, event)
    assert commands.main(command_args()) == 0
    assert len(recorder.calls) == 1


def test_autofix_without_artifact_comments_nothing_to_fix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    fake.add_run(REPO, 600, HEAD, conclusion="success")
    recorder = ApplyRecorder(autofix.AutofixResult(True, "", False, ""))
    monkeypatch.setattr(autofix, "apply", recorder)
    configure(tmp_path, monkeypatch, fake, comment_event("cropshare autofix"))
    assert commands.main(command_args()) == 0
    assert recorder.calls == []
    assert len(comments(fake)) == 1
    assert "nothing to fix" in comments(fake)[0]


def test_autofix_not_pushed_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    fake.add_run(REPO, 600, HEAD)
    fake.add_artifact(REPO, 600, b"zip")
    monkeypatch.setattr(autofix, "apply", ApplyRecorder(autofix.AutofixResult(False, "", False, "fork says no")))
    configure(tmp_path, monkeypatch, fake, comment_event("cropshare autofix"))
    assert commands.main(command_args()) == 0
    assert comments(fake) == ["`cropshare autofix` did not push: fork says no"]


def test_autofix_failure_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = pull_fake()
    fake.add_run(REPO, 600, HEAD)
    fake.add_artifact(REPO, 600, b"zip")
    monkeypatch.setattr(autofix, "apply", ApplyRecorder(autofix.ArtifactError("hostile")))
    monkeypatch.setenv("GITHUB_RUN_ID", "999")
    configure(tmp_path, monkeypatch, fake, comment_event("cropshare autofix"))
    assert commands.main(command_args()) == 1
    assert comments(fake) == [f"`cropshare autofix` failed. See [the workflow run](https://github.test/{REPO}/actions/runs/999)."]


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


def test_autofix_command_end_to_end_forces_fix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scn = make_scenario(tmp_path, config_text="ci:\n  autofix_prs: false\nrepos: []\n")
    scn.publish(scn.artifact())
    configure(tmp_path, monkeypatch, scn.fake, comment_event("cropshare autofix"), server_url=scn.server.url)
    assert commands.main(command_args()) == 0
    new_head = scn.branch_head()
    assert new_head != scn.head
    statuses = scn.fake.requests("POST", f"repos/{REPO}/statuses/{{sha}}")
    assert [(c.path.rsplit("/", 1)[1], c.json["state"]) for c in statuses] == [(new_head, "success")]
    assert comments(scn.fake) == []


def test_autofix_command_with_hostile_artifact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(make_zip({"../../escape": b"x"}))
    configure(tmp_path, monkeypatch, scn.fake, comment_event("cropshare autofix"), server_url=scn.server.url)
    assert commands.main(command_args()) == 1
    assert scn.branch_head() == scn.head
    assert "failed" in comments(scn.fake)[0]
