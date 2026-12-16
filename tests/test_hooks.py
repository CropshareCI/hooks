from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import pytest

from cropshare import cli
from cropshare import gitutil
from cropshare import hooks

FIXTURES = Path(__file__).parent / "fixtures_hooks"
IDENTITY = {
    "GIT_AUTHOR_NAME": "Ada",
    "GIT_AUTHOR_EMAIL": "ada@example.com",
    "GIT_COMMITTER_NAME": "Ada",
    "GIT_COMMITTER_EMAIL": "ada@example.com",
}


def hook(hook_id: str, script: str, files: str) -> str:
    return (
        f"  - id: {hook_id}\n"
        f"    name: {hook_id}\n"
        f"    entry: {sys.executable} {FIXTURES / script}\n"
        f"    language: system\n"
        f"    files: '{files}'\n"
    )


def make_config(ci: str = "") -> str:
    text = (
        "repos:\n- repo: local\n  hooks:\n"
        + hook("strip", "strip_whitespace.py", r"\.(txt|py)$")
        + hook("clear-outputs", "clear_outputs.py", r"\.ipynb$")
        + hook("forbid-todo", "forbid_todo.py", r"\.md$")
    )
    return text + (f"ci:\n{ci}" if ci else "")


def notebook(source: str, with_outputs: bool) -> str:
    cell = {
        "cell_type": "code",
        "execution_count": 3 if with_outputs else None,
        "metadata": {},
        "outputs": [{"output_type": "stream", "name": "stdout", "text": [source]}] if with_outputs else [],
        "source": [source],
    }
    return json.dumps({"cells": [cell], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}, indent=1, sort_keys=True) + "\n"


def commit_files(repo: Path, files: dict[str, str], message: str, date: str) -> str:
    for name, content in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    gitutil.git("add", "-A", cwd=repo)
    env = {**IDENTITY, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    gitutil.git("commit", "--quiet", "-m", message, cwd=repo, env=env)
    return gitutil.output("rev-parse", "HEAD", cwd=repo)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("PRE_COMMIT_HOME", str(tmp_path / "pc-home"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    for name, value in IDENTITY.items():
        monkeypatch.setenv(name, value)


def outputs(tmp_path: Path) -> dict[str, str]:
    path = tmp_path / "output"
    if not path.exists():
        return {}
    return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


def single_repo(tmp_path: Path, files: dict[str, str], ci: str = "") -> Path:
    repo = tmp_path / "work"
    gitutil.init(repo)
    commit_files(repo, {".pre-commit-config.yaml": make_config(ci), **files}, "initial", "2026-01-01T00:00:00Z")
    return repo


def run_cli(repo: Path, monkeypatch, *extra: str) -> int:
    monkeypatch.chdir(repo)
    return cli.main(["run", *extra])


def test_clean_repository_passes(tmp_path, monkeypatch):
    repo = single_repo(tmp_path, {"a.txt": "fine\n"})
    assert run_cli(repo, monkeypatch, "--artifact-dir", str(tmp_path / "artifact")) == 0
    assert outputs(tmp_path) == {"result": "passed", "fixable": "false", "rewrite": "false", "fix": "", "fix_too_large": "false"}
    assert not (tmp_path / "artifact").exists()
    assert "Cropshare hooks: passed" in (tmp_path / "summary").read_text()


def test_fixable_failure_writes_patch_and_meta(tmp_path, monkeypatch):
    repo = single_repo(tmp_path, {"a.txt": "trailing   \n"})
    head = gitutil.output("rev-parse", "HEAD", cwd=repo)
    artifact = tmp_path / "artifact"
    assert run_cli(repo, monkeypatch, "--artifact-dir", str(artifact), "--pr", "7") == 1
    assert outputs(tmp_path)["result"] == "failed"
    assert outputs(tmp_path)["fixable"] == "true"
    meta = json.loads((artifact / "cropshare.json").read_text())
    assert meta == {"version": 1, "pr": 7, "head_sha": head, "base_sha": "", "clean_after_fix": True, "rewrite": None}
    patch = (artifact / "cropshare.patch").read_bytes()
    gitutil.git("checkout", "--", ".", cwd=repo)
    gitutil.apply_patch(repo, patch)
    assert (repo / "a.txt").read_text() == "trailing\n"


def test_fix_that_leaves_other_failures_is_not_clean(tmp_path, monkeypatch):
    repo = single_repo(tmp_path, {"a.txt": "x  \n", "notes.md": "TODO\n"})
    artifact = tmp_path / "artifact"
    assert run_cli(repo, monkeypatch, "--artifact-dir", str(artifact)) == 1
    assert json.loads((artifact / "cropshare.json").read_text())["clean_after_fix"] is False


def test_failure_without_changes_is_not_fixable(tmp_path, monkeypatch):
    repo = single_repo(tmp_path, {"notes.md": "TODO: later\n"})
    artifact = tmp_path / "artifact"
    assert run_cli(repo, monkeypatch, "--artifact-dir", str(artifact)) == 1
    assert outputs(tmp_path) == {"result": "failed", "fixable": "false", "rewrite": "false", "fix": "", "fix_too_large": "false"}
    assert not artifact.exists()


def test_skip_is_honoured(tmp_path, monkeypatch):
    repo = single_repo(tmp_path, {"notes.md": "TODO\n"}, "  skip: [forbid-todo]\n")
    assert run_cli(repo, monkeypatch) == 0


def test_invalid_config_is_an_error(tmp_path, monkeypatch):
    repo = single_repo(tmp_path, {"a.txt": "ok\n"}, "  skip: [missing-hook]\n")
    assert run_cli(repo, monkeypatch) == 1
    assert outputs(tmp_path)["result"] == "error"
    assert "missing-hook" in (tmp_path / "summary").read_text()


def test_missing_config_is_an_error(tmp_path, monkeypatch):
    repo = tmp_path / "bare-work"
    gitutil.init(repo)
    commit_files(repo, {"a.txt": "x\n"}, "initial", "2026-01-01T00:00:00Z")
    assert run_cli(repo, monkeypatch) == 1
    assert outputs(tmp_path)["result"] == "error"


def test_execute_times_out_and_kills(tmp_path):
    run = hooks.execute([sys.executable, "-c", "import time; time.sleep(30)"], cwd=tmp_path, env=None, timeout=1)
    assert run.timed_out
    assert not run.ok


def test_execute_caps_captured_output(tmp_path, monkeypatch, capfd):
    monkeypatch.setattr(hooks, "OUTPUT_LIMIT", 100)
    run = hooks.execute([sys.executable, "-c", "print('x' * 1000)"], cwd=tmp_path, env=None, timeout=30)
    assert run.ok
    assert run.truncated
    assert len(run.output) == 100
    assert "x" * 1000 in capfd.readouterr().out


def test_docker_argv_isolates_the_run(tmp_path):
    sandbox = hooks.DockerSandbox(repo=tmp_path, cache=tmp_path / "cache", image="img", skip="a,b", uid=1000, gid=1000)
    run = sandbox.run_argv("box", tmp_path, hooks.RUN_ALL_ARGS)
    joined = " ".join(run)
    assert run[:2] == ["docker", "run"]
    assert "--network none" in joined
    assert "--cap-drop ALL" in joined
    assert "--security-opt no-new-privileges" in joined
    assert "--user 1000:1000" in joined
    assert "SKIP=a,b" in run
    assert f"type=bind,source={tmp_path / 'cache'},target={hooks.CONTAINER_CACHE},readonly" in run
    assert f"type=bind,source={tmp_path},target={tmp_path}" in run
    install = sandbox.install_argv("box", tmp_path / "w")
    assert "--network" not in install
    assert f"type=bind,source={tmp_path / 'cache'},target={hooks.CONTAINER_CACHE}" in install
    assert install[-2:] == ["pre-commit", "install-hooks"]


def test_docker_timeout_kills_container(tmp_path, monkeypatch):
    killed = []
    real_run = subprocess.run

    def fake_run(argv, **kwargs):
        if argv[1:2] == ["kill"]:
            killed.append(argv[2])
            return subprocess.CompletedProcess(argv, 0)
        return real_run(argv, **kwargs)

    monkeypatch.setattr(hooks.subprocess, "run", fake_run)
    sandbox = hooks.DockerSandbox(repo=tmp_path, cache=tmp_path / "cache", image="img")
    run = sandbox._execute("box-1", [sys.executable, "-c", "import time; time.sleep(30)"], 1)
    assert run.timed_out
    assert killed == ["box-1"]


def test_cache_key_tracks_hook_definitions_only():
    base = {"repos": [{"repo": "https://x", "rev": "v1", "hooks": [{"id": "a"}]}]}
    assert hooks.config_cache_key(base) == hooks.config_cache_key({**base, "ci": {"skip": ["a"]}, "exclude": "^x"})
    bumped = {"repos": [{"repo": "https://x", "rev": "v2", "hooks": [{"id": "a"}]}]}
    assert hooks.config_cache_key(base) != hooks.config_cache_key(bumped)
    assert hooks.config_cache_key(base) != hooks.config_cache_key({**base, "default_language_version": {"python": "3.12"}})


def make_pull_request(tmp_path: Path, ci: str, commits: list[tuple[dict[str, str], str]]) -> tuple[Path, str, str]:
    origin = tmp_path / "origin"
    gitutil.init(origin)
    base = commit_files(origin, {".pre-commit-config.yaml": make_config(ci), "README.txt": "base\n"}, "base", "2026-01-01T00:00:00Z")
    for index, (files, message) in enumerate(commits):
        commit_files(origin, files, message, f"2026-02-0{index + 1}T12:00:00+02:00")
    head = gitutil.output("rev-parse", "HEAD", cwd=origin)
    work = tmp_path / "work"
    gitutil.init(work)
    gitutil.git("remote", "add", "origin", origin.as_uri(), cwd=work)
    gitutil.git("fetch", "--quiet", "--depth=1", "origin", head, cwd=work)
    gitutil.git("checkout", "--quiet", "FETCH_HEAD", cwd=work)
    return work, base, head


def commit_fields(repo: Path, sha: str) -> tuple[str, str, str]:
    return (
        gitutil.output("log", "-1", "--format=%an <%ae> %ad|%cn <%ce> %cd", "--date=raw", sha, cwd=repo),
        gitutil.git("log", "-1", "--format=%B", sha, cwd=repo).stdout.decode(),
        gitutil.output("log", "-1", "--format=%P", sha, cwd=repo),
    )


def test_history_rewrite_cleans_every_commit(tmp_path, monkeypatch):
    commits = [
        ({"analysis.ipynb": notebook("print(1)", True)}, "add analysis"),
        ({"analysis.ipynb": notebook("print(2)", True), "helper.py": "x = 1\n"}, "rework analysis\n\nwith a body"),
        ({"helper.py": "x = 2   \n"}, "tweak helper"),
    ]
    work, base, head = make_pull_request(tmp_path, "  history_rewrite: ['*.ipynb']\n", commits)
    artifact = tmp_path / "artifact"
    code = run_cli(work, monkeypatch, "--artifact-dir", str(artifact), "--pr", "4", "--base-sha", base)
    assert code == 1
    assert outputs(tmp_path)["rewrite"] == "true"
    meta = json.loads((artifact / "cropshare.json").read_text())
    rewrite = meta["rewrite"]
    assert rewrite["base"] == base
    assert rewrite["old_head"] == head
    assert rewrite["commits"] == 3
    assert rewrite["remaining_patch"] == "cropshare-remaining.patch"

    verify = tmp_path / "verify"
    gitutil.init(verify)
    gitutil.git("fetch", "--quiet", (tmp_path / "origin").as_uri(), head, cwd=verify)
    gitutil.git("bundle", "verify", str(artifact / rewrite["bundle"]), cwd=verify)
    gitutil.git("fetch", "--quiet", str(artifact / rewrite["bundle"]), "refs/cropshare/rewrite", cwd=verify)
    originals = gitutil.output("rev-list", "--reverse", f"{base}..{head}", cwd=verify).split()
    rewritten = gitutil.output("rev-list", "--reverse", f"{base}..{rewrite['new_head']}", cwd=verify).split()
    assert len(rewritten) == 3
    assert rewritten[-1] == rewrite["new_head"]
    for original, new in zip(originals, rewritten):
        assert commit_fields(verify, original)[:2] == commit_fields(verify, new)[:2]
        changed = gitutil.output("diff", "--name-only", original, new, cwd=verify).split()
        assert set(changed) <= {"analysis.ipynb"}
        content = gitutil.output("show", f"{new}:analysis.ipynb", cwd=verify)
        assert json.loads(content)["cells"][0]["outputs"] == []
    assert commit_fields(verify, rewritten[0])[2] == base

    remaining = (artifact / "cropshare-remaining.patch").read_bytes()
    gitutil.git("checkout", "--quiet", rewrite["new_head"], cwd=verify)
    gitutil.apply_patch(verify, remaining)
    final_tree = gitutil.output("write-tree", cwd=verify)
    expected_tree = hooks.tree_with_patch(verify, head, (artifact / "cropshare.patch").read_bytes())
    assert final_tree == expected_tree
    assert "rewrite the 3 commit(s)" in (tmp_path / "summary").read_text()


def test_rewrite_skipped_when_only_other_files_change(tmp_path, monkeypatch):
    commits = [({"helper.py": "x = 2   \n"}, "tweak helper")]
    work, base, _ = make_pull_request(tmp_path, "  history_rewrite: ['*.ipynb']\n", commits)
    artifact = tmp_path / "artifact"
    run_cli(work, monkeypatch, "--artifact-dir", str(artifact), "--pr", "4", "--base-sha", base)
    assert json.loads((artifact / "cropshare.json").read_text())["rewrite"] is None
    assert not (artifact / "cropshare-rewrite.bundle").exists()


def test_merge_commits_fall_back_to_plain_patch(tmp_path, monkeypatch, capsys):
    origin = tmp_path / "origin"
    gitutil.init(origin)
    ci = "  history_rewrite: ['*.ipynb']\n"
    base = commit_files(origin, {".pre-commit-config.yaml": make_config(ci), "README.txt": "base\n"}, "base", "2026-01-01T00:00:00Z")
    gitutil.git("checkout", "--quiet", "-b", "side", cwd=origin)
    commit_files(origin, {"side.txt": "side\n"}, "side", "2026-01-02T00:00:00Z")
    gitutil.git("checkout", "--quiet", "-", cwd=origin)
    commit_files(origin, {"analysis.ipynb": notebook("print(1)", True)}, "notebook", "2026-01-03T00:00:00Z")
    gitutil.git("merge", "--quiet", "--no-edit", "side", cwd=origin, env=IDENTITY)
    head = gitutil.output("rev-parse", "HEAD", cwd=origin)
    work = tmp_path / "work"
    gitutil.init(work)
    gitutil.git("remote", "add", "origin", origin.as_uri(), cwd=work)
    gitutil.git("fetch", "--quiet", "origin", head, cwd=work)
    gitutil.git("checkout", "--quiet", "FETCH_HEAD", cwd=work)
    artifact = tmp_path / "artifact"
    run_cli(work, monkeypatch, "--artifact-dir", str(artifact), "--pr", "9", "--base-sha", base)
    assert json.loads((artifact / "cropshare.json").read_text())["rewrite"] is None
    assert (artifact / "cropshare.patch").read_bytes()
    assert not (artifact / "cropshare-rewrite.bundle").exists()
    assert "merge commits" in capsys.readouterr().out


def test_run_without_github_environment(tmp_path, monkeypatch):
    for name in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "GITHUB_EVENT_PATH", "GITHUB_REPOSITORY"):
        monkeypatch.delenv(name, raising=False)
    repo = single_repo(tmp_path, {"a.txt": "fine\n"})
    args = argparse.Namespace(
        sandbox="none", image="", docker="docker", artifact_dir="", pr=0, base_sha="", install_timeout=60, run_timeout=60
    )
    monkeypatch.chdir(repo)
    assert hooks.main(args) == 0


def test_fix_output_carries_the_artifact(tmp_path, monkeypatch):
    import base64
    import io
    import zipfile

    repo = single_repo(tmp_path, {"a.txt": "trailing   \n"})
    artifact = tmp_path / "artifact"
    assert run_cli(repo, monkeypatch, "--artifact-dir", str(artifact), "--pr", "3") == 1
    values = outputs(tmp_path)
    assert values["fix_too_large"] == "false"
    archive = zipfile.ZipFile(io.BytesIO(base64.b64decode(values["fix"])))
    assert sorted(archive.namelist()) == ["cropshare.json", "cropshare.patch"]
    assert archive.read("cropshare.patch") == (artifact / "cropshare.patch").read_bytes()


def test_oversized_fix_is_not_emitted(tmp_path, monkeypatch):
    monkeypatch.setattr(hooks, "FIX_OUTPUT_LIMIT", 10)
    repo = single_repo(tmp_path, {"a.txt": "trailing   \n"})
    assert run_cli(repo, monkeypatch, "--artifact-dir", str(tmp_path / "artifact"), "--pr", "3") == 1
    values = outputs(tmp_path)
    assert values["fix"] == ""
    assert values["fix_too_large"] == "true"


def make_branch_with_dirty_base(tmp_path: Path, ci: str) -> tuple[Path, str, str]:
    origin = tmp_path / "origin"
    gitutil.init(origin)
    base = commit_files(
        origin,
        {".pre-commit-config.yaml": make_config(ci), "old.txt": "untouched but dirty   \n"},
        "base",
        "2026-01-01T00:00:00Z",
    )
    commit_files(origin, {"new.txt": "clean\n"}, "add a clean file", "2026-01-02T00:00:00Z")
    head = gitutil.output("rev-parse", "HEAD", cwd=origin)
    work = tmp_path / "work"
    gitutil.init(work)
    gitutil.git("remote", "add", "origin", origin.as_uri(), cwd=work)
    gitutil.git("fetch", "--quiet", "--depth=1", "origin", head, cwd=work)
    gitutil.git("checkout", "--quiet", "FETCH_HEAD", cwd=work)
    return work, base, head


def test_changed_files_only_ignores_untouched_files(tmp_path, monkeypatch):
    work, base, _ = make_branch_with_dirty_base(tmp_path, "  changed_files_only: true\n")
    artifact = tmp_path / "artifact"
    assert run_cli(work, monkeypatch, "--artifact-dir", str(artifact), "--pr", "5", "--base-sha", base) == 0
    assert outputs(tmp_path)["result"] == "passed"
    assert (work / "old.txt").read_text() == "untouched but dirty   \n"


def test_all_files_is_the_default(tmp_path, monkeypatch):
    work, base, _ = make_branch_with_dirty_base(tmp_path, "")
    artifact = tmp_path / "artifact"
    assert run_cli(work, monkeypatch, "--artifact-dir", str(artifact), "--pr", "5", "--base-sha", base) == 1
    assert b"old.txt" in (artifact / "cropshare.patch").read_bytes()


def test_changed_files_only_still_fixes_changed_files(tmp_path, monkeypatch):
    origin = tmp_path / "origin"
    gitutil.init(origin)
    base = commit_files(
        origin,
        {".pre-commit-config.yaml": make_config("  changed_files_only: true\n"), "old.txt": "dirty   \n"},
        "base",
        "2026-01-01T00:00:00Z",
    )
    commit_files(origin, {"new.txt": "also dirty   \n"}, "add a dirty file", "2026-01-02T00:00:00Z")
    head = gitutil.output("rev-parse", "HEAD", cwd=origin)
    work = tmp_path / "work"
    gitutil.init(work)
    gitutil.git("remote", "add", "origin", origin.as_uri(), cwd=work)
    gitutil.git("fetch", "--quiet", "--depth=1", "origin", head, cwd=work)
    gitutil.git("checkout", "--quiet", "FETCH_HEAD", cwd=work)
    artifact = tmp_path / "artifact"
    assert run_cli(work, monkeypatch, "--artifact-dir", str(artifact), "--pr", "5", "--base-sha", base) == 1
    patch = (artifact / "cropshare.patch").read_bytes()
    assert b"new.txt" in patch
    assert b"old.txt" not in patch


@pytest.mark.parametrize("base", ["", "0" * 40])
def test_changed_files_only_without_a_base_checks_everything(tmp_path, monkeypatch, base):
    work, _, _ = make_branch_with_dirty_base(tmp_path, "  changed_files_only: true\n")
    assert run_cli(work, monkeypatch, "--base-sha", base) == 1
