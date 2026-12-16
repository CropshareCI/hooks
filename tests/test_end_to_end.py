from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from cropshare import autofix
from cropshare import cli
from cropshare import config
from tests.fakegithub import FakeGitHub
from tests.fakegithub import GitServer
from tests.fakegithub import git
from tests.test_hooks import make_config
from tests.test_hooks import notebook

REPO = "owner/repo"
PR = 12
AUTHOR = {
    "GIT_AUTHOR_NAME": "Ada",
    "GIT_AUTHOR_EMAIL": "ada@example.com",
    "GIT_COMMITTER_NAME": "Ada",
    "GIT_COMMITTER_EMAIL": "ada@example.com",
}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("PRE_COMMIT_HOME", str(tmp_path / "pc-home"))
    for name in ("CROPSHARE_PUSH_TOKEN", "CROPSHARE_TOKEN", "GITHUB_TOKEN", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)


def commit(work: Path, files: dict[str, str], message: str, day: int) -> str:
    for name, text in files.items():
        (work / name).write_text(text)
    git(work, "add", "-A")
    stamp = f"2026-03-{day:02d}T09:30:00+01:00"
    git(work, "commit", "--quiet", "-m", message, env={**AUTHOR, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp})
    return git(work, "rev-parse", "HEAD")


def publish_pull_request(tmp_path: Path, ci: str) -> tuple[GitServer, str, list[str]]:
    server = GitServer(tmp_path / "server")
    server.create(REPO)
    author = tmp_path / "author"
    author.mkdir()
    git(author, "init", "--quiet", "--initial-branch=main")
    base = commit(author, {config.CONFIG_FILE: make_config(ci), "README.txt": "base\n"}, "base", 1)
    git(author, "checkout", "--quiet", "-b", "feature")
    commits = [
        commit(author, {"analysis.ipynb": notebook("print(1)", True)}, "add analysis", 2),
        commit(author, {"analysis.ipynb": notebook("print(2)", True), "helper.py": "x = 1   \n"}, "rework\n\nbody text", 3),
    ]
    url = f"{server.url}/{REPO}.git"
    git(author, "push", "--quiet", url, "main:refs/heads/main", "feature:refs/heads/feature", f"feature:refs/pull/{PR}/head")
    return server, base, commits


def untrusted_check(tmp_path: Path, monkeypatch, server: GitServer, head: str, base: str) -> Path:
    work = tmp_path / "checkout"
    work.mkdir()
    git(work, "init", "--quiet")
    git(work, "remote", "add", "origin", f"{server.url}/{REPO}.git")
    git(work, "fetch", "--quiet", "--depth=1", "origin", head)
    git(work, "checkout", "--quiet", "FETCH_HEAD")
    artifact = tmp_path / "artifact"
    outputs = tmp_path / "check-outputs"
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    monkeypatch.chdir(work)
    assert cli.main(["run", "--pr", str(PR), "--base-sha", base, "--artifact-dir", str(artifact)]) == 1
    monkeypatch.delenv("GITHUB_OUTPUT")
    return artifact


def handed_over_fix(tmp_path: Path) -> bytes:
    values = dict(line.split("=", 1) for line in (tmp_path / "check-outputs").read_text().splitlines() if "=" in line)
    assert values["fix_too_large"] == "false"
    return base64.b64decode(values["fix"])


def trusted_fake(ci: str, base: str, head: str) -> FakeGitHub:
    fake = FakeGitHub()
    fake.add_pull(
        REPO,
        PR,
        {
            "state": "open",
            "commits": 2,
            "maintainer_can_modify": False,
            "head": {"sha": head, "ref": "feature", "repo": {"full_name": REPO}},
            "base": {"sha": base, "ref": "main", "repo": {"full_name": REPO}},
            "user": {"login": "ada"},
        },
    )
    fake.add_file(REPO, config.CONFIG_FILE, make_config(ci), ref=head)
    fake.accept_writes(REPO)
    return fake


def statuses(fake: FakeGitHub) -> list[tuple[str, str]]:
    return [(call.params["sha"], call.json["state"]) for call in fake.requests("POST", f"repos/{REPO}/statuses/{{sha}}")]


def test_notebook_history_is_rewritten_end_to_end(tmp_path, monkeypatch):
    ci = "  history_rewrite: ['*.ipynb']\n"
    server, base, commits = publish_pull_request(tmp_path, ci)
    head = commits[-1]
    artifact = untrusted_check(tmp_path, monkeypatch, server, head, base)
    assert json.loads((artifact / config.META_FILE).read_text())["rewrite"]["commits"] == 2

    fake = trusted_fake(ci, base, head)
    result = autofix.apply(fake.client(server_url=server.url), REPO, data=handed_over_fix(tmp_path), expected_sha=head, pr=PR)

    assert result.pushed
    assert result.rewritten
    new_head = server.ref(REPO, "refs/heads/feature")
    assert result.sha == new_head
    history = server.log(REPO, f"{base}..{new_head}", "%H|%an|%ad|%s")
    subjects = [line.split("|")[3] for line in reversed(history)]
    assert subjects[:2] == ["add analysis", "rework"]
    assert len(history) == 3
    for sha in [line.split("|")[0] for line in history]:
        shown = git(server.path(REPO), "show", f"{sha}:analysis.ipynb")
        assert json.loads(shown)["cells"][0]["outputs"] == []
    assert git(server.path(REPO), "show", f"{new_head}:helper.py") == "x = 1"
    for original in commits:
        assert original not in server.log(REPO, new_head)
    assert (new_head, "success") in statuses(fake)
    objects = git(server.path(REPO), "cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype)")
    audit = [
        sha for sha, kind in (line.split() for line in objects.splitlines())
        if kind == "commit" and git(server.path(REPO), "log", "-1", "--format=%s", sha).startswith("[cropshare] record the history rewrite")
    ]
    assert len(audit) == 1
    assert git(server.path(REPO), "rev-list", "--parents", "-n", "1", audit[0]) == audit[0]
    assert git(server.path(REPO), "rev-parse", f"refs/cropshare/audit/pr-{PR}/{head}") == audit[0]
    assert git(server.path(REPO), "branch", "--contains", audit[0]) == ""


def test_plain_autofix_end_to_end(tmp_path, monkeypatch):
    server, base, commits = publish_pull_request(tmp_path, "")
    head = commits[-1]
    artifact = untrusted_check(tmp_path, monkeypatch, server, head, base)
    assert json.loads((artifact / config.META_FILE).read_text())["rewrite"] is None

    fake = trusted_fake("", base, head)
    result = autofix.apply(fake.client(server_url=server.url), REPO, data=handed_over_fix(tmp_path), expected_sha=head, pr=PR)

    assert result.pushed
    assert not result.rewritten
    new_head = server.ref(REPO, "refs/heads/feature")
    assert server.log(REPO, new_head)[1] == head
    assert git(server.path(REPO), "log", "-1", "--format=%an", new_head) == "github-actions[bot]"
    assert json.loads(git(server.path(REPO), "show", f"{new_head}:analysis.ipynb"))["cells"][0]["outputs"] == []
    assert (new_head, "success") in statuses(fake)
