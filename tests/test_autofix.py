from __future__ import annotations

import argparse
import base64
import json
import subprocess
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path

import pytest

from cropshare import autofix
from cropshare import config
from cropshare import github
from cropshare import gitutil
from cropshare.github import ACTIONS_BOT
from cropshare.github import GitHub
from tests.fakegithub import FakeGitHub
from tests.fakegithub import GitServer
from tests.fakegithub import git
from tests.fakegithub import make_zip

REPO = "owner/repo"
FORK = "contributor/repo"
PR = 7
RUN_ID = 501
PLAIN_CONFIG = "repos: []\n"
REWRITE_CONFIG = "ci:\n  history_rewrite: ['*.ipynb']\nrepos: []\n"
QUIET_REWRITE_CONFIG = "ci:\n  history_rewrite: ['*.ipynb']\n  history_rewrite_notice: false\nrepos: []\n"
DIRTY_NOTEBOOK = '{"cells": [], "outputs": ["secret"]}\n'
CLEAN_NOTEBOOK = '{"cells": []}\n'
RUN_URL = f"https://github.test/{REPO}/actions/runs/{RUN_ID}"


def identity(name: str, email: str, when: int) -> dict[str, str]:
    return {
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_AUTHOR_DATE": f"{1700000000 + when} +0100",
        "GIT_COMMITTER_NAME": f"{name} Committer",
        "GIT_COMMITTER_EMAIL": f"committer-{email}",
        "GIT_COMMITTER_DATE": f"{1700000500 + when} -0500",
    }


@pytest.fixture(autouse=True)
def isolated_git(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("CROPSHARE_PUSH_TOKEN", "CROPSHARE_TOKEN", "GITHUB_TOKEN", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)


def diff(work: Path, old: str, new: str) -> bytes:
    return subprocess.run(
        ("git", "diff", "--binary", "--no-color", old, new),
        cwd=work,
        capture_output=True,
        check=True,
    ).stdout


@dataclass
class Scenario:
    tmp: Path
    fake: FakeGitHub
    gh: GitHub
    server: GitServer
    work: Path
    head_repo: str
    base: str = ""
    commits: list[str] = field(default_factory=list)
    pull: dict = field(default_factory=dict)
    data: bytes = b""

    @property
    def head(self) -> str:
        return self.commits[-1]

    def commit(self, files: dict[str, str], message: str, env: dict[str, str]) -> str:
        for name, text in files.items():
            (self.work / name).write_text(text)
        git(self.work, "add", "-A")
        git(self.work, "commit", "--quiet", "--no-verify", "-m", message, env=env)
        return git(self.work, "rev-parse", "HEAD")

    def fixed_tree(self) -> str:
        git(self.work, "checkout", "--quiet", "--force", self.head)
        (self.work / "a.ipynb").write_text(CLEAN_NOTEBOOK.replace("cells", "cellz"))
        (self.work / "b.py").write_text("x = 1\n")
        git(self.work, "add", "-A")
        tree = git(self.work, "write-tree")
        git(self.work, "reset", "--quiet", "--hard", self.head)
        return tree

    def patch(self) -> bytes:
        return diff(self.work, self.head, self.fixed_tree())

    def branch_head(self) -> str:
        return self.server.ref(self.head_repo, "refs/heads/feature")

    def artifact(self, meta: dict | None = None, extra: dict[str, bytes] | None = None, patch: bytes | None = None) -> bytes:
        payload = {
            "version": 1,
            "pr": PR,
            "head_sha": self.head,
            "base_sha": self.base,
            "clean_after_fix": True,
            "rewrite": None,
            **(meta or {}),
        }
        files = {
            config.META_FILE: json.dumps(payload).encode(),
            config.PATCH_FILE: self.patch() if patch is None else patch,
            **(extra or {}),
        }
        return make_zip(files)

    def publish(self, data: bytes) -> None:
        self.data = data

    def apply(self, **kwargs) -> autofix.AutofixResult:
        options = {"data": self.data, "expected_sha": self.head, "run_url": RUN_URL, **kwargs}
        return autofix.apply(self.gh, REPO, **options)


def make_scenario(
    tmp_path: Path,
    *,
    config_text: str = PLAIN_CONFIG,
    fork: bool = False,
    maintainer_can_modify: bool = True,
    head_author: tuple[str, str] = ("Cy", "cy@example.com"),
) -> Scenario:
    server = GitServer(tmp_path / "server")
    server.create(REPO)
    head_repo = FORK if fork else REPO
    if fork:
        server.create(FORK)
    fake = FakeGitHub()
    work = tmp_path / "work"
    work.mkdir()
    git(work, "init", "--quiet", "--initial-branch=main")
    scn = Scenario(tmp_path, fake, fake.client(server_url=server.url), server, work, head_repo)
    first = {config.CONFIG_FILE: config_text, "README": "hello\n"}
    scn.base = scn.commit(first, "initial", identity("Base", "base@example.com", 0))
    git(work, "checkout", "--quiet", "-b", "feature")
    notebook = {"a.ipynb": DIRTY_NOTEBOOK}
    scn.commits.append(scn.commit(notebook, "add notebook\n\nwith a body", identity("Ada", "ada@example.com", 1)))
    second = {"b.py": "x = 1   \n", "a.ipynb": DIRTY_NOTEBOOK.replace("cells", "cellz")}
    scn.commits.append(scn.commit(second, "add code", identity("Bob", "bob@example.com", 2)))
    scn.commits.append(scn.commit({"c.txt": "c\n"}, "third", identity(*head_author, 3)))
    git(work, "push", "--quiet", f"{server.url}/{REPO}.git", "main:refs/heads/main", f"feature:refs/pull/{PR}/head")
    git(work, "push", "--quiet", f"{server.url}/{head_repo}.git", "main:refs/heads/main", "feature:refs/heads/feature")
    scn.pull = {
        "state": "open",
        "commits": len(scn.commits),
        "maintainer_can_modify": maintainer_can_modify,
        "head": {"sha": scn.head, "ref": "feature", "repo": {"full_name": head_repo}},
        "base": {"sha": scn.base, "ref": "main", "repo": {"full_name": REPO}},
        "user": {"login": "ada"},
    }
    fake.add_pull(REPO, PR, scn.pull)
    fake.add_file(REPO, config.CONFIG_FILE, config_text, ref=scn.head)
    fake.add_run(REPO, RUN_ID, scn.head, head_repository={"full_name": head_repo})
    fake.accept_writes(REPO)
    return scn


def build_rewrite(scn: Scenario, *, tamper: bool = False, alter_message: bool = False) -> tuple[str, bytes]:
    parent = scn.base
    env = {"GIT_INDEX_FILE": str(scn.tmp / "rewrite-index")}
    names = tuple(identity("", "", 0))
    for position, sha in enumerate(scn.commits):
        git(scn.work, "read-tree", sha, env=env)
        notebook = git(scn.work, "show", f"{sha}:a.ipynb")
        cleaned = CLEAN_NOTEBOOK if '"cells"' in notebook else CLEAN_NOTEBOOK.replace("cells", "cellz")
        blob = git(scn.work, "hash-object", "-w", "--stdin", input_bytes=cleaned.encode())
        git(scn.work, "update-index", "--cacheinfo", f"100644,{blob},a.ipynb", env=env)
        if tamper and position == 0:
            evil = git(scn.work, "hash-object", "-w", "--stdin", input_bytes=b"print('pwned')\n")
            git(scn.work, "update-index", "--add", "--cacheinfo", f"100644,{evil},evil.py", env=env)
        tree = git(scn.work, "write-tree", env=env)
        fields = git(scn.work, "log", "-1", "--format=%an%x00%ae%x00%ad%x00%cn%x00%ce%x00%cd", "--date=raw", sha).split("\x00")
        message = git(scn.work, "cat-file", "commit", sha).split("\n\n", 1)[1] + "\n"
        if alter_message and position == 1:
            message = "changed\n"
        parent = git(
            scn.work, "commit-tree", tree, "-p", parent, input_bytes=message.encode(), env=dict(zip(names, fields, strict=True))
        )
    git(scn.work, "update-ref", "refs/cropshare/rewrite", parent)
    bundle = scn.tmp / "rewrite.bundle"
    git(scn.work, "bundle", "create", "--quiet", str(bundle), f"{scn.base}..refs/cropshare/rewrite")
    return parent, bundle.read_bytes()


def rewrite_meta(scn: Scenario, new_head: str, remaining: bool) -> dict:
    return {
        "rewrite": {
            "base": scn.base,
            "old_head": scn.head,
            "new_head": new_head,
            "commits": len(scn.commits),
            "bundle": "cropshare-rewrite.bundle",
            "remaining_patch": "cropshare-remaining.patch" if remaining else None,
        }
    }


def rewrite_artifact(scn: Scenario, new_head: str, bundle: bytes) -> bytes:
    extra = {
        "cropshare-rewrite.bundle": bundle,
        "cropshare-remaining.patch": diff(scn.work, new_head, scn.fixed_tree()),
    }
    return scn.artifact(rewrite_meta(scn, new_head, True), extra)


def statuses(fake: FakeGitHub) -> list[tuple[str, str, str]]:
    return [
        (c.path.rsplit("/", 1)[1], c.json["state"], c.json.get("target_url", ""))
        for c in fake.requests("POST", f"repos/{REPO}/statuses/{{sha}}")
    ]


def commit_message(server: GitServer, repo: str, sha: str) -> str:
    return git(server.path(repo), "cat-file", "commit", sha).split("\n\n", 1)[1]


def test_plain_autofix_pushes_bot_commit(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact())
    result = scn.apply()
    assert result.pushed and not result.rewritten
    assert scn.branch_head() == result.sha
    bare = scn.server.path(REPO)
    assert git(bare, "rev-parse", f"{result.sha}^") == scn.head
    assert git(bare, "log", "-1", "--format=%an|%ae|%cn|%ce", result.sha) == "|".join(ACTIONS_BOT * 2)
    assert commit_message(scn.server, REPO, result.sha) + "\n" == config.DEFAULT_AUTOFIX_COMMIT_MSG
    assert git(bare, "show", f"{result.sha}:b.py") == "x = 1"
    assert git(bare, "rev-parse", f"{result.sha}^{{tree}}") == scn.fixed_tree()
    assert statuses(scn.fake) == [(result.sha, "success", RUN_URL)]
    contexts = {c.json["context"] for c in scn.fake.requests("POST", f"repos/{REPO}/statuses/{{sha}}")}
    assert contexts == {"cropshare/pre-commit"}


def test_failure_status_when_hooks_still_fail(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact({"clean_after_fix": False}))
    result = scn.apply(run_url="https://example.test/run")
    assert result.pushed
    assert statuses(scn.fake) == [(result.sha, "failure", "https://example.test/run")]


def test_custom_commit_message(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, config_text="ci:\n  autofix_commit_msg: 'style: fixes'\nrepos: []\n")
    scn.publish(scn.artifact())
    result = scn.apply()
    assert commit_message(scn.server, REPO, result.sha) == "style: fixes"


def test_autofix_prs_false_needs_force(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, config_text="ci:\n  autofix_prs: false\nrepos: []\n")
    scn.publish(scn.artifact())
    result = scn.apply()
    assert not result.pushed
    assert "cropshare autofix" in result.message
    assert scn.branch_head() == scn.head
    forced = scn.apply(force=True)
    assert forced.pushed
    assert scn.branch_head() == forced.sha


def test_stale_pull_request_head_is_not_pushed(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact())
    scn.fake.add_pull(REPO, PR, {**scn.pull, "head": {**scn.pull["head"], "sha": scn.commits[0]}})
    result = scn.apply()
    assert not result.pushed
    assert scn.branch_head() == scn.head
    assert statuses(scn.fake) == []


def test_artifact_for_other_sha_is_not_pushed(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact({"head_sha": scn.commits[0]}))
    assert not scn.apply().pushed
    assert scn.branch_head() == scn.head


def test_run_for_other_sha_is_not_pushed(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact())
    assert not scn.apply(expected_sha=scn.commits[0]).pushed
    assert scn.branch_head() == scn.head


def test_closed_pull_request_is_not_pushed(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact())
    scn.fake.add_pull(REPO, PR, {**scn.pull, "state": "closed"})
    assert not scn.apply().pushed


def test_missing_config_at_head(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact())
    scn.fake.route("GET", f"repos/{REPO}/contents/{config.CONFIG_FILE}", {"message": "Not Found"}, status=404)
    result = scn.apply()
    assert not result.pushed
    assert "not found" in result.message


def test_fork_without_maintainer_edits_is_not_pushed(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, fork=True, maintainer_can_modify=False)
    scn.publish(scn.artifact())
    result = scn.apply(push_token="push-token")
    assert not result.pushed
    assert "maintainers" in result.message
    assert scn.branch_head() == scn.head


def test_fork_needs_push_token(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, fork=True)
    scn.publish(scn.artifact())
    result = scn.apply()
    assert not result.pushed
    assert "CROPSHARE_PUSH_TOKEN" in result.message


def test_fork_push_with_push_token_retriggers(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, fork=True)
    scn.publish(scn.artifact())
    result = scn.apply(push_token="push-token")
    assert result.pushed
    assert scn.branch_head() == result.sha
    assert scn.server.ref(REPO, "refs/heads/main") == scn.base
    assert statuses(scn.fake) == []


def test_deleted_head_repository(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact())
    scn.fake.add_pull(REPO, PR, {**scn.pull, "head": {**scn.pull["head"], "repo": None}})
    result = scn.apply()
    assert not result.pushed
    assert "no longer exists" in result.message


def test_retrigger_always_uses_push_token_and_skips_status(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact())
    result = scn.apply(push_token="push-token", retrigger="always")
    assert result.pushed
    assert statuses(scn.fake) == []


def test_retrigger_always_without_push_token_posts_status(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact())
    result = scn.apply(retrigger="always")
    assert result.pushed
    assert [s[:2] for s in statuses(scn.fake)] == [(result.sha, "success")]


def test_retrigger_never_ignores_push_token_for_same_repository(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact())
    result = scn.apply(push_token="push-token")
    assert result.pushed
    assert [s[:2] for s in statuses(scn.fake)] == [(result.sha, "success")]


def test_loop_guard(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, head_author=ACTIONS_BOT)
    scn.publish(scn.artifact())
    result = scn.apply()
    assert not result.pushed
    assert "loop" in result.message
    assert scn.branch_head() == scn.head
    assert scn.apply(force=True).pushed


def test_loop_guard_with_app_identity(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, head_author=("fixer[bot]", "99+fixer[bot]@users.noreply.github.com"))
    scn.fake.route("GET", "users/fixer%5Bbot%5D", {"id": 99, "login": "fixer[bot]"})
    scn.publish(scn.artifact())
    assert not scn.apply(app_slug="fixer").pushed
    assert scn.branch_head() == scn.head


@pytest.mark.parametrize(
    "files, symlinks",
    [
        ({"../evil": b"x"}, {}),
        ({"/tmp/evil": b"x"}, {}),
        ({"nested/../../evil": b"x"}, {}),
        ({"C:/evil": b"x"}, {}),
        ({"dir\\..\\evil": b"x"}, {}),
        ({"./cropshare.json": b"{}"}, {}),
        ({}, {"link": "/etc/passwd"}),
    ],
)
def test_malicious_zip_entries_are_rejected(tmp_path: Path, files: dict[str, bytes], symlinks: dict[str, str]) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(make_zip({config.PATCH_FILE: scn.patch(), **files}, symlinks=symlinks))
    with pytest.raises(autofix.ArtifactError):
        scn.apply()
    assert scn.branch_head() == scn.head
    assert not (tmp_path / "evil").exists()


def test_extract_artifact_size_cap(tmp_path: Path) -> None:
    data = make_zip({"big": b"0" * 4096})
    with pytest.raises(autofix.ArtifactError):
        autofix.extract_artifact(data, tmp_path / "out", limit=1024)
    assert autofix.extract_artifact(data, tmp_path / "ok", limit=1 << 20) == {"big": (tmp_path / "ok" / "big").resolve()}


def test_garbage_artifact_is_rejected(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(b"not a zip")
    with pytest.raises(autofix.ArtifactError):
        scn.apply()


@pytest.mark.parametrize(
    "meta",
    [
        {"version": 2},
        {"pr": "7"},
        {"pr": True},
        {"head_sha": "HEAD"},
        {"head_sha": "--upload-pack=touch"},
        {"clean_after_fix": "yes"},
        {"rewrite": {"base": "0" * 40, "old_head": "0" * 40, "new_head": "0" * 40, "commits": 1, "bundle": "../b"}},
        {"rewrite": {"base": "0" * 40, "old_head": "0" * 40, "new_head": "0" * 40, "commits": 0, "bundle": "b"}},
        {"rewrite": {"base": "0" * 40, "old_head": "0" * 40, "new_head": "0" * 40, "commits": 1, "bundle": "missing"}},
        {"rewrite": "yes"},
    ],
)
def test_invalid_metadata_is_rejected(tmp_path: Path, meta: dict) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact(meta))
    with pytest.raises(autofix.ArtifactError):
        scn.apply()
    assert scn.branch_head() == scn.head


def test_patch_touching_git_dir_is_rejected(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    hostile = (
        b"diff --git a/.git/hooks/post-commit b/.git/hooks/post-commit\n"
        b"new file mode 100755\n--- /dev/null\n+++ b/.git/hooks/post-commit\n"
        b"@@ -0,0 +1 @@\n+touch pwned\n"
    )
    scn.publish(scn.artifact(patch=hostile))
    with pytest.raises(autofix.AutofixError):
        scn.apply()
    assert scn.branch_head() == scn.head


def test_rewrite_happy_path(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, config_text=REWRITE_CONFIG)
    new_head, bundle = build_rewrite(scn)
    scn.publish(rewrite_artifact(scn, new_head, bundle))
    result = scn.apply()
    assert result.pushed and result.rewritten
    bare = scn.server.path(REPO)
    assert scn.branch_head() == result.sha
    chain = git(bare, "rev-list", "--reverse", f"{scn.base}..{result.sha}").splitlines()
    assert chain[:-1] == git(scn.work, "rev-list", "--reverse", f"{scn.base}..{new_head}").splitlines()
    fmt = "--format=%an|%ae|%ad|%cn|%ce|%cd|%B"
    originals = [git(scn.work, "log", "-1", fmt, "--date=raw", c) for c in scn.commits]
    assert [git(bare, "log", "-1", fmt, "--date=raw", c) for c in chain[:-1]] == originals
    for sha in chain[:-1]:
        assert "secret" not in git(bare, "show", f"{sha}:a.ipynb")
    assert git(bare, "log", "-1", "--format=%ae", result.sha) == ACTIONS_BOT[1]
    assert commit_message(scn.server, REPO, result.sha) + "\n" == config.DEFAULT_AUTOFIX_COMMIT_MSG
    assert git(bare, "rev-parse", f"{result.sha}^{{tree}}") == scn.fixed_tree()
    assert [s[:2] for s in statuses(scn.fake)] == [(result.sha, "success")]


def test_rewrite_without_remaining_patch(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, config_text=REWRITE_CONFIG)
    new_head, bundle = build_rewrite(scn)
    patch = diff(scn.work, scn.head, git(scn.work, "rev-parse", f"{new_head}^{{tree}}"))
    artifact = scn.artifact(rewrite_meta(scn, new_head, False), {"cropshare-rewrite.bundle": bundle}, patch=patch)
    scn.publish(artifact)
    result = scn.apply()
    assert result.rewritten
    assert result.sha == new_head == scn.branch_head()


def test_rewrite_lease_protects_moved_branch(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, config_text=REWRITE_CONFIG)
    new_head, bundle = build_rewrite(scn)
    scn.publish(rewrite_artifact(scn, new_head, bundle))
    git(scn.work, "checkout", "--quiet", scn.head)
    moved = scn.commit({"d.txt": "d\n"}, "late push", identity("Ada", "ada@example.com", 9))
    git(scn.work, "push", "--quiet", f"{scn.server.url}/{REPO}.git", f"{moved}:refs/heads/feature")
    with pytest.raises(gitutil.GitError):
        scn.apply()
    assert scn.branch_head() == moved


@pytest.mark.parametrize(
    "tamper, alter_message, reason",
    [(True, False, "changes 'evil.py'"), (False, True, "author, committer, dates and message")],
)
def test_tampered_rewrite_falls_back_to_plain_patch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], tamper: bool, alter_message: bool, reason: str
) -> None:
    scn = make_scenario(tmp_path, config_text=REWRITE_CONFIG)
    new_head, bundle = build_rewrite(scn, tamper=tamper, alter_message=alter_message)
    scn.publish(rewrite_artifact(scn, new_head, bundle))
    result = scn.apply()
    assert result.pushed and not result.rewritten
    bare = scn.server.path(REPO)
    assert git(bare, "rev-parse", f"{result.sha}^") == scn.head
    assert "evil.py" not in git(bare, "ls-tree", "--name-only", result.sha).splitlines()
    assert git(bare, "rev-parse", f"{result.sha}^{{tree}}") == scn.fixed_tree()
    out = capsys.readouterr().out
    assert "::warning::history rewrite rejected" in out
    assert reason in out


def test_rewrite_with_wrong_old_head_falls_back(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    scn = make_scenario(tmp_path, config_text=REWRITE_CONFIG)
    new_head, bundle = build_rewrite(scn)
    meta = rewrite_meta(scn, new_head, True)
    meta["rewrite"]["old_head"] = scn.commits[1]
    extra = {
        "cropshare-rewrite.bundle": bundle,
        "cropshare-remaining.patch": diff(scn.work, new_head, scn.fixed_tree()),
    }
    scn.publish(scn.artifact(meta, extra))
    result = scn.apply()
    assert result.pushed and not result.rewritten
    assert "old_head" in capsys.readouterr().out


def test_rewrite_with_wrong_commit_count_falls_back(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, config_text=REWRITE_CONFIG)
    new_head, bundle = build_rewrite(scn)
    meta = rewrite_meta(scn, new_head, True)
    meta["rewrite"]["commits"] = 2
    extra = {
        "cropshare-rewrite.bundle": bundle,
        "cropshare-remaining.patch": diff(scn.work, new_head, scn.fixed_tree()),
    }
    scn.publish(scn.artifact(meta, extra))
    result = scn.apply()
    assert result.pushed and not result.rewritten


def test_rewrite_with_mismatched_final_tree_falls_back(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, config_text=REWRITE_CONFIG)
    new_head, bundle = build_rewrite(scn)
    extra = {"cropshare-rewrite.bundle": bundle, "cropshare-remaining.patch": b""}
    scn.publish(scn.artifact(rewrite_meta(scn, new_head, True), extra))
    result = scn.apply()
    assert result.pushed and not result.rewritten
    assert git(scn.server.path(REPO), "rev-parse", f"{result.sha}^") == scn.head


def test_rewrite_ignored_without_history_rewrite_config(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    new_head, bundle = build_rewrite(scn)
    scn.publish(rewrite_artifact(scn, new_head, bundle))
    result = scn.apply()
    assert result.pushed and not result.rewritten
    assert git(scn.server.path(REPO), "rev-parse", f"{result.sha}^") == scn.head


def configure_actions_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: FakeGitHub, server_url: str, name: str, event: dict
) -> Path:
    path = tmp_path / "event.json"
    path.write_text(json.dumps(event))
    outputs = tmp_path / "outputs"
    outputs.write_text("")
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    monkeypatch.setenv("GITHUB_EVENT_NAME", name)
    monkeypatch.setenv("GITHUB_REPOSITORY", REPO)
    monkeypatch.setenv("GITHUB_API_URL", fake.api_url)
    monkeypatch.setenv("GITHUB_SERVER_URL", server_url)
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    monkeypatch.setenv("CROPSHARE_TOKEN", "api-token")
    monkeypatch.setattr(github, "urllib_transport", fake)
    return outputs


def read_outputs(path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def autofix_args(**overrides) -> argparse.Namespace:
    defaults = {
        "expected_sha": "",
        "pr": PR,
        "result": "failed",
        "force": False,
        "fix_env": "CROPSHARE_FIX",
        "app_slug": "",
        "push_token_env": "CROPSHARE_PUSH_TOKEN",
        "retrigger": "never",
        "run_url": RUN_URL,
        "report_only": False,
    }
    return argparse.Namespace(**{**defaults, **overrides})


def hand_over(monkeypatch: pytest.MonkeyPatch, data: bytes) -> None:
    monkeypatch.setenv("CROPSHARE_FIX", base64.b64encode(data).decode())


def run_main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scn: Scenario, event_name: str = "pull_request") -> Path:
    return configure_actions_env(tmp_path, monkeypatch, scn.fake, scn.server.url, event_name, {})


def test_main_posts_statuses_and_pushes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scn = make_scenario(tmp_path)
    outputs = run_main(tmp_path, monkeypatch, scn)
    hand_over(monkeypatch, scn.artifact())
    assert autofix.main(autofix_args(expected_sha=scn.head)) == 0
    new_head = scn.branch_head()
    assert new_head != scn.head
    assert statuses(scn.fake) == [(scn.head, "failure", RUN_URL), (new_head, "success", RUN_URL)]
    assert read_outputs(outputs) == {"pushed": "true", "sha": new_head, "rewritten": "false"}
    assert "Cropshare autofix" in (tmp_path / "summary.md").read_text()


def test_main_passed_posts_status_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scn = make_scenario(tmp_path)
    outputs = run_main(tmp_path, monkeypatch, scn)
    assert autofix.main(autofix_args(expected_sha=scn.head, result="passed")) == 0
    assert statuses(scn.fake) == [(scn.head, "success", RUN_URL)]
    assert read_outputs(outputs)["pushed"] == "false"


def test_main_push_event_only_posts_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scn = make_scenario(tmp_path)
    run_main(tmp_path, monkeypatch, scn, "push")
    hand_over(monkeypatch, scn.artifact())
    assert autofix.main(autofix_args(expected_sha=scn.head, pr=0)) == 0
    assert statuses(scn.fake) == [(scn.head, "failure", RUN_URL)]
    assert scn.branch_head() == scn.head


def test_main_error_result_posts_error_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scn = make_scenario(tmp_path)
    run_main(tmp_path, monkeypatch, scn)
    assert autofix.main(autofix_args(expected_sha=scn.head, result="error")) == 0
    assert [s[:2] for s in statuses(scn.fake)] == [(scn.head, "error")]


def test_main_defers_fork_pull_requests_in_the_check_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scn = make_scenario(tmp_path, fork=True)
    outputs = run_main(tmp_path, monkeypatch, scn)
    hand_over(monkeypatch, scn.artifact())
    monkeypatch.setenv("CROPSHARE_PUSH_TOKEN", "secret-token")
    assert autofix.main(autofix_args(expected_sha=scn.head)) == 0
    assert scn.branch_head() == scn.head
    assert read_outputs(outputs)["pushed"] == "false"
    assert "fix workflow" in (tmp_path / "summary.md").read_text()


def test_main_pushes_fork_fix_from_the_fix_workflow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scn = make_scenario(tmp_path, fork=True)
    run_main(tmp_path, monkeypatch, scn, "workflow_run")
    hand_over(monkeypatch, scn.artifact())
    monkeypatch.setenv("MY_PUSH_TOKEN", "secret-token")
    assert autofix.main(autofix_args(expected_sha=scn.head, push_token_env="MY_PUSH_TOKEN")) == 0
    assert scn.branch_head() != scn.head
    assert [s[1] for s in statuses(scn.fake)] == ["failure"]


def test_main_read_only_token_skips_status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scn = make_scenario(tmp_path)
    scn.fake.route("POST", f"repos/{REPO}/statuses/{{sha}}", {"message": "Resource not accessible"}, status=403)
    run_main(tmp_path, monkeypatch, scn)
    assert autofix.main(autofix_args(expected_sha=scn.head, result="passed")) == 0


def test_main_too_large_fix_is_explained(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scn = make_scenario(tmp_path)
    run_main(tmp_path, monkeypatch, scn)
    monkeypatch.setenv("CROPSHARE_FIX_TOO_LARGE", "true")
    assert autofix.main(autofix_args(expected_sha=scn.head)) == 0
    assert "too large" in (tmp_path / "summary.md").read_text()


def test_main_rejects_invalid_base64(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scn = make_scenario(tmp_path)
    outputs = run_main(tmp_path, monkeypatch, scn)
    monkeypatch.setenv("CROPSHARE_FIX", "not base64!")
    assert autofix.main(autofix_args(expected_sha=scn.head)) == 1
    assert read_outputs(outputs)["pushed"] == "false"


def test_main_reports_hostile_fix_as_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    scn = make_scenario(tmp_path)
    outputs = run_main(tmp_path, monkeypatch, scn)
    hand_over(monkeypatch, make_zip({"../escape": b"x"}))
    assert autofix.main(autofix_args(expected_sha=scn.head)) == 1
    assert "::error::" in capsys.readouterr().out
    assert read_outputs(outputs)["pushed"] == "false"


def test_fix_for_another_pull_request_is_not_pushed(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact({"pr": PR + 1}))
    assert not scn.apply(pr=PR).pushed
    assert scn.branch_head() == scn.head


def audit_commits(bare: Path) -> list[str]:
    listing = git(bare, "cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype)")
    commits = [line.split()[0] for line in listing.splitlines() if line.endswith(" commit")]
    return [c for c in commits if git(bare, "log", "-1", "--format=%s", c).startswith("[cropshare] record the history rewrite")]


def commit_comments(fake: FakeGitHub) -> list[tuple[str, str]]:
    return [(c.params["sha"], c.json["body"]) for c in fake.requests("POST", f"repos/{REPO}/commits/{{sha}}/comments")]


def test_rewrite_records_the_fix_archive_under_a_hidden_ref(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, config_text=REWRITE_CONFIG)
    new_head, bundle = build_rewrite(scn)
    scn.publish(rewrite_artifact(scn, new_head, bundle))
    result = scn.apply()
    assert result.rewritten
    bare = scn.server.path(REPO)
    [record] = audit_commits(bare)
    assert git(bare, "rev-parse", f"refs/cropshare/audit/pr-{PR}/{scn.head}") == record
    assert git(bare, "rev-list", "--parents", "-n", "1", record) == record
    path = f".cropshare/autofix-{scn.head[:12]}.zip"
    assert git(bare, "ls-tree", "-r", "--name-only", record) == path
    archive = subprocess.run(("git", "cat-file", "blob", f"{record}:{path}"), cwd=bare, capture_output=True, check=True).stdout
    assert archive == scn.data
    message = git(bare, "log", "-1", "--format=%B", record)
    assert f"Cropshare-Pull-Request: {PR}" in message
    assert f"Cropshare-Old-Head: {scn.head}" in message
    assert f"Cropshare-New-Head: {result.sha}" in message
    assert "Cropshare-Commits: 3" in message
    assert git(bare, "log", "-1", "--format=%an", record) == ACTIONS_BOT[0]
    assert git(bare, "branch", "--contains", record) == ""
    assert commit_comments(scn.fake) == []


def test_rewrite_notice_can_be_turned_off(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path, config_text=QUIET_REWRITE_CONFIG)
    new_head, bundle = build_rewrite(scn)
    scn.publish(rewrite_artifact(scn, new_head, bundle))
    result = scn.apply()
    assert result.rewritten
    bare = scn.server.path(REPO)
    assert audit_commits(bare) == []
    assert git(bare, "for-each-ref", "refs/cropshare") == ""
    assert commit_comments(scn.fake) == []


def test_plain_fix_has_no_audit_commit(tmp_path: Path) -> None:
    scn = make_scenario(tmp_path)
    scn.publish(scn.artifact())
    assert scn.apply().pushed
    assert audit_commits(scn.server.path(REPO)) == []
    assert commit_comments(scn.fake) == []


def test_main_report_only_posts_status_without_pushing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scn = make_scenario(tmp_path, fork=True)
    outputs = run_main(tmp_path, monkeypatch, scn, "pull_request_target")
    hand_over(monkeypatch, scn.artifact())
    monkeypatch.setenv("CROPSHARE_PUSH_TOKEN", "secret-token")
    assert autofix.main(autofix_args(expected_sha=scn.head, report_only=True)) == 0
    assert scn.branch_head() == scn.head
    assert statuses(scn.fake) == [(scn.head, "failure", RUN_URL)]
    assert read_outputs(outputs)["pushed"] == "false"
    assert "turned off" in (tmp_path / "summary.md").read_text()
