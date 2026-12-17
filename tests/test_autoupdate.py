from __future__ import annotations

import os
import subprocess
from datetime import datetime
from datetime import timezone
from pathlib import Path

import pytest

from cropshare import autoupdate
from cropshare import cli
from cropshare import config
from cropshare import github
from cropshare.autoupdate import Update
from tests.fake_github_autoupdate import API_URL
from tests.fake_github_autoupdate import FakeGitHub

REPO = "acme/widgets"
UPDATE_LABEL = f"acme:{config.UPDATE_BRANCH}"


def day(year: int, month: int, dom: int) -> datetime:
    return datetime(year, month, dom, 6, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("schedule", "now", "due"),
    [
        ("weekly", day(2026, 12, 16), True),
        ("weekly", day(2026, 2, 28), True),
        ("monthly", day(2026, 12, 1), True),
        ("monthly", day(2026, 12, 7), True),
        ("monthly", day(2026, 12, 8), False),
        ("monthly", day(2026, 12, 31), False),
        ("quarterly", day(2026, 1, 1), True),
        ("quarterly", day(2026, 4, 7), True),
        ("quarterly", day(2026, 7, 3), True),
        ("quarterly", day(2026, 10, 5), True),
        ("quarterly", day(2026, 10, 8), False),
        ("quarterly", day(2026, 2, 1), False),
        ("quarterly", day(2026, 3, 7), False),
        ("quarterly", day(2026, 12, 1), False),
    ],
)
def test_is_due(schedule, now, due):
    assert autoupdate.is_due(schedule, now) is due


def test_is_due_rejects_unknown_schedule():
    with pytest.raises(ValueError):
        autoupdate.is_due("daily", day(2026, 1, 1))


def test_rev_updates_matches_by_position_and_url():
    before = {
        "repos": [
            {"repo": "https://github.com/psf/black", "rev": "23.1.0", "hooks": []},
            {"repo": "local", "hooks": []},
            {"repo": "meta", "hooks": []},
            {"repo": "https://github.com/pycqa/isort", "rev": "5.0.0", "hooks": []},
            {"repo": "https://gitlab.com/a/b", "rev": "v1", "hooks": []},
            {"repo": "https://github.com/a/moved", "rev": "1", "hooks": []},
        ]
    }
    after = {
        "repos": [
            {"repo": "https://github.com/psf/black", "rev": "23.3.0", "hooks": []},
            {"repo": "local", "hooks": []},
            {"repo": "meta", "hooks": []},
            {"repo": "https://github.com/pycqa/isort", "rev": "5.0.0", "hooks": []},
            {"repo": "https://gitlab.com/a/b", "rev": "v2", "hooks": []},
            {"repo": "https://github.com/b/moved", "rev": "2", "hooks": []},
        ]
    }
    assert autoupdate.rev_updates(before, after) == [
        Update("https://github.com/psf/black", "23.1.0", "23.3.0"),
        Update("https://gitlab.com/a/b", "v1", "v2"),
    ]


def test_rev_updates_with_no_repos():
    assert autoupdate.rev_updates({}, {"repos": []}) == []


def test_render_body_links_github_repos_only():
    body = autoupdate.render_body(
        [
            Update("https://github.com/psf/black", "23.1.0", "23.3.0"),
            Update("https://github.com/pycqa/flake8.git", "6.0.0", "7.0.0"),
            Update("https://gitlab.com/pycqa/flake8", "3.9.0", "3.9.2"),
            Update("http://github.com/insecure/repo", "1", "2"),
            Update("git@github.com:ssh/repo.git", "a", "b"),
        ],
        "https://github.com",
    )
    assert body == (
        "updates:\n"
        "- [github.com/psf/black: 23.1.0 → 23.3.0](https://github.com/psf/black/compare/23.1.0...23.3.0)\n"
        "- [github.com/pycqa/flake8: 6.0.0 → 7.0.0](https://github.com/pycqa/flake8/compare/6.0.0...7.0.0)\n"
        "- gitlab.com/pycqa/flake8: 3.9.0 → 3.9.2\n"
        "- github.com/insecure/repo: 1 → 2\n"
        "- git@github.com:ssh/repo: a → b\n"
        "<!-- cropshare-autoupdate -->\n"
    )


def test_render_body_empty():
    assert autoupdate.render_body([], "https://github.com") == "updates:\n<!-- cropshare-autoupdate -->\n"


def test_docker_command_is_sandboxed_with_network():
    command = autoupdate.docker_command("/work/repo", image="img:1", docker="podman", name="c1")
    assert command[:2] == ["podman", "run"]
    assert "--network" not in command
    joined = " ".join(command)
    assert f"--user {os.getuid()}:{os.getgid()}" in joined
    assert "--cap-drop ALL" in joined
    assert "--security-opt no-new-privileges" in joined
    assert "--env HOME=/tmp" in joined
    assert "--env GIT_CONFIG_COUNT=1 --env GIT_CONFIG_KEY_0=safe.directory --env GIT_CONFIG_VALUE_0=*" in joined
    assert "--volume /work/repo:/work/repo --workdir /work/repo" in joined
    assert command[-3:] == ["img:1", "pre-commit", "autoupdate"]


def run_git(*args: str, cwd: Path) -> str:
    return subprocess.run(("git", *args), cwd=cwd, capture_output=True, check=True, text=True).stdout.strip()


@pytest.fixture
def git_sandbox(tmp_path, monkeypatch):
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text(
        "[user]\n\tname = Tester\n\temail = tester@example.test\n"
        "[init]\n\tdefaultBranch = main\n"
        "[commit]\n\tgpgsign = false\n"
        "[tag]\n\tgpgsign = false\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("CROPSHARE_TOKEN", "PRE_COMMIT_HOME", "GIT_DIR", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def make_hook_repo(path: Path, v1_hook: str, v2_hook: str) -> Path:
    path.mkdir()
    run_git("init", "--quiet", cwd=path)
    manifest = path / ".pre-commit-hooks.yaml"
    manifest.write_text(f"- id: {v1_hook}\n  name: first\n  entry: noop\n  language: fail\n")
    run_git("add", ".", cwd=path)
    run_git("commit", "--quiet", "-m", "first", cwd=path)
    run_git("tag", "v1", cwd=path)
    manifest.write_text(f"- id: {v2_hook}\n  name: second\n  entry: noop\n  language: fail\n")
    run_git("commit", "--quiet", "-am", "second", cwd=path)
    run_git("tag", "v2", cwd=path)
    return path


@pytest.fixture
def hook_repo(git_sandbox):
    return make_hook_repo(git_sandbox / "hook-repo", "noop", "noop")


class Site:
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.server = root / "server"
        self.server_url = f"file://{self.server}"
        self.bare = self.server / f"{REPO}.git"
        self.bare.mkdir(parents=True)
        run_git("init", "--quiet", "--bare", cwd=self.bare)
        self.work = root / "work"
        self.work.mkdir()
        run_git("init", "--quiet", cwd=self.work)
        self.fake = FakeGitHub(repo=REPO, bare=self.bare, user_ids={"cropshare-bot[bot]": 777})
        self.outputs = root / "outputs"
        self.summary = root / "summary"
        monkeypatch.setattr(github, "urllib_transport", self.fake)
        for name, value in {
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_TOKEN": "api-token",
            "CROPSHARE_PUSH_TOKEN": "push-token",
            "GITHUB_API_URL": API_URL,
            "GITHUB_SERVER_URL": self.server_url,
            "GITHUB_EVENT_NAME": "schedule",
            "GITHUB_OUTPUT": str(self.outputs),
            "GITHUB_STEP_SUMMARY": str(self.summary),
        }.items():
            monkeypatch.setenv(name, value)

    def publish_config(self, text: str, branch: str = "main") -> None:
        (self.work / config.CONFIG_FILE).write_text(text)
        run_git("add", ".", cwd=self.work)
        run_git("commit", "--quiet", "-m", "config", cwd=self.work)
        run_git("push", "--quiet", "--force", str(self.bare), f"HEAD:refs/heads/{branch}", cwd=self.work)

    def open_update_pr(self, number: int = 7) -> None:
        run_git("push", "--quiet", str(self.bare), f"HEAD:refs/heads/{config.UPDATE_BRANCH}", cwd=self.work)
        self.fake.pulls.append(
            {
                "number": number,
                "html_url": f"https://github.test/{REPO}/pull/{number}",
                "state": "open",
                "head": {"ref": config.UPDATE_BRANCH, "label": UPDATE_LABEL},
                "base": {"ref": "main"},
                "title": "old title",
                "body": "old body",
            }
        )

    def branch_exists(self, branch: str) -> bool:
        proc = subprocess.run(
            ("git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"), cwd=self.bare, capture_output=True, check=False
        )
        return proc.returncode == 0

    def read_outputs(self) -> dict[str, str]:
        lines = self.outputs.read_text().splitlines() if self.outputs.exists() else []
        return dict(line.split("=", 1) for line in lines)

    def run(self, *extra: str) -> int:
        args = cli.build_parser().parse_args(["autoupdate", "--app-slug", "cropshare-bot", *extra])
        return args.func(args)


@pytest.fixture
def site(git_sandbox, monkeypatch):
    return Site(git_sandbox, monkeypatch)


def consumer_config(hook_repo: Path, rev: str, ci: str = "") -> str:
    return (
        "repos:\n"
        f"- repo: {hook_repo}\n"
        f"  rev: {rev}\n"
        "  hooks:\n"
        "  - id: noop\n"
        "- repo: local\n"
        "  hooks:\n"
        "  - id: tidy\n"
        "    name: tidy\n"
        "    entry: tidy\n"
        "    language: fail\n" + ci
    )


CUSTOM_MESSAGE_CI = "ci:\n  autoupdate_commit_msg: |\n    chore: bump hooks\n\n    weekly refresh\n"


@pytest.mark.parametrize("existing_pr", [False, True])
def test_main_pushes_update_branch_and_opens_pr(site, hook_repo, existing_pr):
    site.publish_config(consumer_config(hook_repo, "v1", CUSTOM_MESSAGE_CI))
    if existing_pr:
        site.open_update_pr()

    assert site.run() == 0

    updated_config = run_git("show", f"{config.UPDATE_BRANCH}:{config.CONFIG_FILE}", cwd=site.bare)
    assert "rev: v2" in updated_config
    assert "rev: v1" not in updated_config
    commit_info = run_git("log", "-1", "--format=%an|%ae|%B", config.UPDATE_BRANCH, cwd=site.bare)
    assert commit_info == "cropshare-bot[bot]|777+cropshare-bot[bot]@users.noreply.github.com|chore: bump hooks\n\nweekly refresh"
    parent = run_git("rev-parse", f"{config.UPDATE_BRANCH}~1", cwd=site.bare)
    assert parent == run_git("rev-parse", "main", cwd=site.bare)

    expected_body = autoupdate.render_body([Update(str(hook_repo), "v1", "v2")], site.server_url)
    assert expected_body == f"updates:\n- {hook_repo}: v1 → v2\n<!-- cropshare-autoupdate -->\n"
    lookups = site.fake.calls_to("GET", f"repos/{REPO}/pulls")
    assert lookups and all(c.query == {"head": UPDATE_LABEL, "state": "open"} for c in lookups)
    assert all(c.token == "push-token" for c in lookups)
    creates = site.fake.calls_to("POST", f"repos/{REPO}/pulls")
    edits = site.fake.calls_to("PATCH", f"repos/{REPO}/pulls/7")
    if existing_pr:
        assert creates == []
        assert len(edits) == 1
        assert edits[0].body == {"title": "chore: bump hooks", "body": expected_body}
        assert edits[0].token == "push-token"
        pr_url = f"https://github.test/{REPO}/pull/7"
    else:
        assert edits == []
        assert len(creates) == 1
        assert creates[0].token == "push-token"
        assert creates[0].body == {
            "title": "chore: bump hooks",
            "head": config.UPDATE_BRANCH,
            "base": "main",
            "body": expected_body,
        }
        pr_url = f"https://github.test/{REPO}/pull/100"
    assert site.fake.calls_to("GET", f"repos/{REPO}/contents/{config.CONFIG_FILE}")[0].query == {"ref": "main"}
    assert site.fake.calls_to("GET", f"repos/{REPO}")[0].token == "api-token"
    assert site.read_outputs() == {"updated": "true", "pr": pr_url}
    summary = site.summary.read_text()
    assert pr_url in summary
    assert f"{hook_repo}: v1 → v2" in summary


def test_main_closes_open_pr_when_nothing_changes(site, hook_repo):
    site.publish_config(consumer_config(hook_repo, "v2"))
    site.open_update_pr()
    assert site.branch_exists(config.UPDATE_BRANCH)

    assert site.run() == 0

    assert site.fake.comments == [(7, autoupdate.NO_UPDATES_COMMENT)]
    closes = site.fake.calls_to("PATCH", f"repos/{REPO}/pulls/7")
    assert [c.body for c in closes] == [{"state": "closed"}]
    assert closes[0].token == "push-token"
    assert site.fake.pulls[0]["state"] == "closed"
    assert not site.branch_exists(config.UPDATE_BRANCH)
    assert site.fake.calls_to("POST", f"repos/{REPO}/pulls") == []
    assert site.read_outputs() == {"updated": "false", "pr": ""}


def test_main_without_open_pr_and_no_change_only_tries_branch_delete(site, hook_repo):
    site.publish_config(consumer_config(hook_repo, "v2"))

    assert site.run() == 0

    assert site.fake.comments == []
    assert len(site.fake.calls_to("DELETE", f"git/refs/heads/{config.UPDATE_BRANCH}")) == 1
    assert site.read_outputs() == {"updated": "false", "pr": ""}


def test_main_reads_config_from_autoupdate_branch(site, hook_repo):
    site.publish_config(consumer_config(hook_repo, "v2", "ci:\n  autoupdate_branch: develop\n"))
    site.publish_config(consumer_config(hook_repo, "v1", "ci:\n  autoupdate_branch: develop\n"), branch="develop")

    assert site.run() == 0

    creates = site.fake.calls_to("POST", f"repos/{REPO}/pulls")
    assert creates[0].body["base"] == "develop"
    assert creates[0].body["title"] == config.DEFAULT_AUTOUPDATE_COMMIT_MSG
    parent = run_git("rev-parse", f"{config.UPDATE_BRANCH}~1", cwd=site.bare)
    assert parent == run_git("rev-parse", "develop", cwd=site.bare)


def test_main_warns_on_partial_update(site, hook_repo, capsys):
    shrinking = make_hook_repo(site.server / "shrinking-hook-repo", "old", "new")
    text = consumer_config(hook_repo, "v1").replace(
        "- repo: local\n",
        f"- repo: {shrinking}\n  rev: v1\n  hooks:\n  - id: old\n- repo: local\n",
    )
    site.publish_config(text)

    assert site.run() == 0

    assert "::warning::pre-commit autoupdate exited with code 1" in capsys.readouterr().out
    updated_config = run_git("show", f"{config.UPDATE_BRANCH}:{config.CONFIG_FILE}", cwd=site.bare)
    assert "rev: v2" in updated_config
    assert "rev: v1" in updated_config
    assert site.read_outputs()["updated"] == "true"


def test_main_fails_when_autoupdate_fails_without_changes(site, capsys):
    missing = site.server / "missing-hook-repo"
    site.publish_config(f"repos:\n- repo: {missing}\n  rev: v0\n  hooks:\n  - id: gone\n")
    site.open_update_pr()

    assert site.run() == 1

    assert "::error::pre-commit autoupdate failed with exit code" in capsys.readouterr().out
    assert site.fake.pulls[0]["state"] == "open"
    assert site.branch_exists(config.UPDATE_BRANCH)
    assert site.read_outputs() == {"updated": "false", "pr": ""}


def test_main_skips_when_schedule_not_due(site, hook_repo, monkeypatch, capsys):
    site.publish_config(consumer_config(hook_repo, "v1", "ci:\n  autoupdate_schedule: quarterly\n"))
    monkeypatch.setattr(autoupdate, "utcnow", lambda: day(2026, 12, 16))

    assert site.run() == 0

    assert "::notice::autoupdate schedule is quarterly" in capsys.readouterr().out
    assert {c.method for c in site.fake.calls} == {"GET"}
    assert not site.branch_exists(config.UPDATE_BRANCH)
    assert site.read_outputs() == {"updated": "false", "pr": ""}


@pytest.mark.parametrize("trigger", ["flag", "workflow_dispatch"])
def test_main_force_ignores_schedule(site, hook_repo, monkeypatch, trigger):
    site.publish_config(consumer_config(hook_repo, "v1", "ci:\n  autoupdate_schedule: quarterly\n"))
    monkeypatch.setattr(autoupdate, "utcnow", lambda: day(2026, 12, 16))
    if trigger == "workflow_dispatch":
        monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")

    assert site.run(*(["--force"] if trigger == "flag" else [])) == 0

    assert site.branch_exists(config.UPDATE_BRANCH)


def test_main_reports_missing_config(site):
    (site.work / "README").write_text("hi\n")
    run_git("add", ".", cwd=site.work)
    run_git("commit", "--quiet", "-m", "drop", cwd=site.work)
    run_git("push", "--quiet", "--force", str(site.bare), "HEAD:refs/heads/main", cwd=site.work)

    assert site.run() == 1

    assert "not found on branch 'main'" in site.summary.read_text()


def test_main_skips_scheduled_runs_when_turned_off(site, hook_repo, capsys):
    site.publish_config(consumer_config(hook_repo, "v1", "ci:\n  autoupdate: false\n"))

    assert site.run() == 0

    assert "::notice::scheduled autoupdate is turned off" in capsys.readouterr().out
    assert {c.method for c in site.fake.calls} == {"GET"}
    assert not site.branch_exists(config.UPDATE_BRANCH)
    assert site.read_outputs() == {"updated": "false", "pr": ""}


@pytest.mark.parametrize("trigger", ["flag", "workflow_dispatch"])
def test_manual_runs_still_update_when_turned_off(site, hook_repo, monkeypatch, trigger):
    site.publish_config(consumer_config(hook_repo, "v1", "ci:\n  autoupdate: false\n"))
    if trigger == "workflow_dispatch":
        monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")

    assert site.run(*(["--force"] if trigger == "flag" else [])) == 0

    assert site.branch_exists(config.UPDATE_BRANCH)
    assert site.read_outputs()["updated"] == "true"
