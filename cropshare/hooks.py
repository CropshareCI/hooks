from __future__ import annotations

import argparse
import base64
import contextlib
import io
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import zipfile
from collections.abc import Callable
from collections.abc import Iterator
from collections.abc import Sequence
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from typing import Any
from typing import Protocol

from cropshare import config
from cropshare import ghactions
from cropshare import gitutil

DEFAULT_CACHE = "~/.cache/cropshare/pre-commit"
CONTAINER_CACHE = "/cropshare-cache"
OUTPUT_LIMIT = 1024 * 1024
SUMMARY_LOG_LIMIT = 60_000
MAX_REWRITE_COMMITS = 250
FIX_OUTPUT_LIMIT = 900_000
DEEPEN_ATTEMPTS = 12
INITIAL_DEEPEN = 50
REMOTE = "origin"
REWRITE_REF = "refs/cropshare/rewrite"
REWRITE_WORKTREE = "cropshare-rewrite"
BUNDLE_FILE = "cropshare-rewrite.bundle"
REMAINING_PATCH_FILE = "cropshare-remaining.patch"
RUN_ALL_ARGS = ("run", "--all-files", "--show-diff-on-failure", "--color=always")
NULL_SHA = re.compile(r"0+")
GIT_SAFE_DIRECTORY_ENV = (
    ("GIT_CONFIG_COUNT", "1"),
    ("GIT_CONFIG_KEY_0", "safe.directory"),
    ("GIT_CONFIG_VALUE_0", "*"),
)
PLAIN_DIFF_CONFIG = ("-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false")
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b[@-_]")
IDENTITY_LINE = re.compile(rb"^(?P<name>.*) <(?P<email>[^<>]*)> (?P<timestamp>-?\d+) (?P<tz>[+-]\d{4})$")
LITERAL_PATHSPECS = {"GIT_LITERAL_PATHSPECS": "1"}


class RewriteError(Exception):
    pass


@dataclass
class HookRun:
    returncode: int
    output: str
    timed_out: bool = False
    truncated: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out


class Sandbox(Protocol):
    def install(self, repo: Path, timeout: int) -> HookRun: ...

    def run(self, cwd: Path, hook_args: Sequence[str], timeout: int) -> HookRun: ...


def _echo(chunk: bytes) -> None:
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is not None:
        buffer.write(chunk)
        buffer.flush()
    else:
        sys.stdout.write(chunk.decode(errors="replace"))
        sys.stdout.flush()


def kill_process_group(proc: subprocess.Popen[bytes]) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        proc.kill()


def execute(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: dict[str, str] | None,
    timeout: int,
    on_timeout: Callable[[subprocess.Popen[bytes]], None] = kill_process_group,
) -> HookRun:
    sys.stdout.flush()
    try:
        proc = subprocess.Popen(
            list(argv),
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as e:
        message = f"cannot start {argv[0]}: {e}\n"
        _echo(message.encode())
        return HookRun(returncode=127, output=message)
    expired = threading.Event()

    def expire() -> None:
        expired.set()
        on_timeout(proc)

    timer = threading.Timer(timeout, expire) if timeout > 0 else None
    if timer is not None:
        timer.daemon = True
        timer.start()
    stream = proc.stdout
    assert stream is not None
    captured = bytearray()
    truncated = False
    try:
        for chunk in iter(lambda: stream.read1(65536), b""):
            _echo(chunk)
            room = OUTPUT_LIMIT - len(captured)
            if len(chunk) > room:
                truncated = True
            captured += chunk[: max(room, 0)]
        returncode = proc.wait()
    finally:
        if timer is not None:
            timer.cancel()
        stream.close()
    return HookRun(
        returncode=returncode,
        output=captured.decode(errors="replace"),
        timed_out=expired.is_set(),
        truncated=truncated,
    )


def cache_root() -> Path:
    return Path(os.environ.get("PRE_COMMIT_HOME") or DEFAULT_CACHE).expanduser()


def config_cache_key(raw: dict[str, Any]) -> str:
    material = {
        "repos": raw.get("repos", []),
        "default_language_version": raw.get("default_language_version", {}),
    }
    canonical = json.dumps(material, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def pre_commit_command() -> list[str]:
    found = shutil.which("pre-commit")
    return [found] if found else [sys.executable, "-m", "pre_commit"]


@dataclass
class LocalSandbox:
    cache: Path
    skip: str = ""

    def environment(self) -> dict[str, str]:
        return {
            **os.environ,
            "PRE_COMMIT_HOME": str(self.cache),
            "PRE_COMMIT_COLOR": "always",
            "SKIP": self.skip,
        }

    def install(self, repo: Path, timeout: int) -> HookRun:
        return execute([*pre_commit_command(), "install-hooks"], cwd=repo, env=self.environment(), timeout=timeout)

    def run(self, cwd: Path, hook_args: Sequence[str], timeout: int) -> HookRun:
        return execute([*pre_commit_command(), *hook_args], cwd=cwd, env=self.environment(), timeout=timeout)


def _bind(source: Path, target: Path | str, *, readonly: bool = False) -> list[str]:
    spec = f"type=bind,source={source},target={target}"
    return ["--mount", f"{spec},readonly" if readonly else spec]


def _env_flags(pairs: Sequence[tuple[str, str]]) -> list[str]:
    return [flag for name, value in pairs for flag in ("-e", f"{name}={value}")]


@dataclass
class DockerSandbox:
    repo: Path
    cache: Path
    image: str
    docker: str = "docker"
    skip: str = ""
    uid: int = field(default_factory=os.getuid)
    gid: int = field(default_factory=os.getgid)

    def _common(self, name: str) -> list[str]:
        return [
            self.docker,
            "run",
            "--rm",
            "--name",
            name,
            "--user",
            f"{self.uid}:{self.gid}",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            *_env_flags(
                (
                    ("HOME", "/tmp"),
                    ("PRE_COMMIT_HOME", CONTAINER_CACHE),
                    ("PRE_COMMIT_COLOR", "always"),
                    *GIT_SAFE_DIRECTORY_ENV,
                )
            ),
        ]

    def install_argv(self, name: str, workdir: Path) -> list[str]:
        return [
            *self._common(name),
            *_bind(self.cache, CONTAINER_CACHE),
            *_bind(workdir, workdir),
            "--workdir",
            str(workdir),
            self.image,
            "pre-commit",
            "install-hooks",
        ]

    def run_argv(self, name: str, cwd: Path, hook_args: Sequence[str]) -> list[str]:
        return [
            *self._common(name),
            "--network",
            "none",
            *_env_flags((("SKIP", self.skip),)),
            *_bind(self.repo, self.repo),
            *_bind(self.cache, CONTAINER_CACHE, readonly=True),
            "--workdir",
            str(cwd),
            self.image,
            "pre-commit",
            *hook_args,
        ]

    def _killer(self, name: str) -> Callable[[subprocess.Popen[bytes]], None]:
        def kill(proc: subprocess.Popen[bytes]) -> None:
            with contextlib.suppress(OSError):
                subprocess.run([self.docker, "kill", name], capture_output=True, check=False, timeout=60)
            kill_process_group(proc)

        return kill

    def _execute(self, name: str, argv: list[str], timeout: int) -> HookRun:
        return execute(argv, cwd=self.repo, env=None, timeout=timeout, on_timeout=self._killer(name))

    def install(self, repo: Path, timeout: int) -> HookRun:
        self.cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="cropshare-install-") as tmp:
            workdir = Path(tmp).resolve()
            shutil.copyfile(repo / config.CONFIG_FILE, workdir / config.CONFIG_FILE)
            gitutil.init(workdir)
            name = container_name()
            return self._execute(name, self.install_argv(name, workdir), timeout)

    def run(self, cwd: Path, hook_args: Sequence[str], timeout: int) -> HookRun:
        name = container_name()
        return self._execute(name, self.run_argv(name, cwd, hook_args), timeout)


def container_name() -> str:
    return f"cropshare-{secrets.token_hex(6)}"


def make_sandbox(args: argparse.Namespace, ci: config.CIConfig, raw: dict[str, Any], repo: Path) -> Sandbox:
    if args.sandbox == "docker":
        return DockerSandbox(
            repo=repo,
            cache=cache_root() / config_cache_key(raw),
            image=args.image,
            docker=args.docker,
            skip=ci.skip_env,
        )
    return LocalSandbox(cache=cache_root(), skip=ci.skip_env)


@dataclass(frozen=True)
class Identity:
    name: str
    email: str
    date: str


@dataclass(frozen=True)
class CommitInfo:
    sha: str
    tree: str
    parents: tuple[str, ...]
    author: Identity
    committer: Identity
    encoding: str
    message: bytes


def _text(value: bytes) -> str:
    return value.decode("utf-8", errors="surrogateescape")


def parse_identity(line: bytes) -> Identity:
    match = IDENTITY_LINE.match(line)
    if match is None:
        raise RewriteError(f"cannot parse identity {_text(line)!r}")
    return Identity(
        name=_text(match["name"]),
        email=_text(match["email"]),
        date=f"@{_text(match['timestamp'])} {_text(match['tz'])}",
    )


def parse_commit(sha: str, raw: bytes) -> CommitInfo:
    header, _, message = raw.partition(b"\n\n")
    headers: dict[bytes, bytes] = {}
    parents: list[str] = []
    for line in header.split(b"\n"):
        if line.startswith(b" "):
            continue
        key, _, value = line.partition(b" ")
        if key == b"parent":
            parents.append(_text(value))
        else:
            headers.setdefault(key, value)
    return CommitInfo(
        sha=sha,
        tree=_text(headers[b"tree"]),
        parents=tuple(parents),
        author=parse_identity(headers[b"author"]),
        committer=parse_identity(headers[b"committer"]),
        encoding=_text(headers.get(b"encoding", b"")),
        message=message,
    )


def read_commit(repo: Path, sha: str) -> CommitInfo:
    return parse_commit(sha, gitutil.git("cat-file", "commit", sha, cwd=repo).stdout)


def commit_tree(repo: Path, original: CommitInfo, tree: str, parent: str) -> str:
    identity = {
        "GIT_AUTHOR_NAME": original.author.name,
        "GIT_AUTHOR_EMAIL": original.author.email,
        "GIT_AUTHOR_DATE": original.author.date,
        "GIT_COMMITTER_NAME": original.committer.name,
        "GIT_COMMITTER_EMAIL": original.committer.email,
        "GIT_COMMITTER_DATE": original.committer.date,
    }
    encoding = ("-c", f"i18n.commitEncoding={original.encoding}") if original.encoding else ()
    proc = gitutil.git(
        *encoding,
        "commit-tree",
        "--no-gpg-sign",
        tree,
        "-p",
        parent,
        cwd=repo,
        env=identity,
        input_bytes=original.message,
    )
    return proc.stdout.decode().strip()


def has_commit(repo: Path, sha: str) -> bool:
    return gitutil.git("cat-file", "-e", f"{sha}^{{commit}}", cwd=repo, check=False).returncode == 0


def is_shallow(repo: Path) -> bool:
    return gitutil.output("rev-parse", "--is-shallow-repository", cwd=repo) == "true"


def merge_base(repo: Path, base_sha: str, head_sha: str) -> str:
    proc = gitutil.git("merge-base", base_sha, head_sha, cwd=repo, check=False)
    return proc.stdout.decode().strip() if proc.returncode == 0 else ""


def fetch_history(repo: Path, base_sha: str, head_sha: str, depth: int) -> None:
    if not has_commit(repo, base_sha):
        depth_args = (f"--depth={depth}",) if is_shallow(repo) else ()
        gitutil.git("fetch", "--quiet", "--no-tags", *depth_args, REMOTE, base_sha, cwd=repo)
    else:
        gitutil.git("fetch", "--quiet", "--no-tags", f"--deepen={depth}", REMOTE, head_sha, base_sha, cwd=repo)


def find_merge_base(repo: Path, base_sha: str, head_sha: str) -> str:
    depth = INITIAL_DEEPEN
    for _ in range(DEEPEN_ATTEMPTS):
        if has_commit(repo, base_sha):
            found = merge_base(repo, base_sha, head_sha)
            if found:
                return found
            if not is_shallow(repo):
                raise RewriteError(f"{base_sha} and {head_sha} have no common ancestor")
        fetch_history(repo, base_sha, head_sha, depth)
        depth *= 2
    raise RewriteError(f"no merge base with {base_sha} after deepening the clone {DEEPEN_ATTEMPTS} times")


def linear_commits(repo: Path, base: str, head_sha: str) -> list[str]:
    if gitutil.output("rev-list", "--merges", "--max-count=1", f"{base}..{head_sha}", cwd=repo):
        raise RewriteError("the pull request contains merge commits")
    commits = gitutil.output("rev-list", "--reverse", "--topo-order", f"{base}..{head_sha}", cwd=repo).split()
    if not commits:
        raise RewriteError("the pull request has no commits beyond its merge base")
    if len(commits) > MAX_REWRITE_COMMITS:
        raise RewriteError(f"the pull request has {len(commits)} commits (limit {MAX_REWRITE_COMMITS})")
    return commits


def changed_paths(repo: Path, old: str, new: str, *, existing_only: bool = False) -> list[str]:
    filters = ("--diff-filter=d",) if existing_only else ()
    out = gitutil.git("diff-tree", "-r", "-z", "--name-only", "--no-renames", *filters, old, new, cwd=repo).stdout
    return [_text(p) for p in out.split(b"\0") if p]


def tree_with_patch(repo: Path, head_sha: str, patch: bytes) -> str:
    with tempfile.TemporaryDirectory(prefix="cropshare-index-") as tmp:
        index = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
        gitutil.git("read-tree", head_sha, cwd=repo, env=index)
        gitutil.git("apply", "--cached", "--whitespace=nowarn", "-", cwd=repo, env=index, input_bytes=patch)
        return gitutil.git("write-tree", cwd=repo, env=index).stdout.decode().strip()


def git_dir(repo: Path) -> Path:
    return Path(gitutil.output("rev-parse", "--absolute-git-dir", cwd=repo))


def remove_worktree(repo: Path, worktree: Path) -> None:
    gitutil.git("worktree", "remove", "--force", "--force", str(worktree), cwd=repo, check=False)
    shutil.rmtree(worktree, ignore_errors=True)
    gitutil.git("worktree", "prune", cwd=repo, check=False)


@contextlib.contextmanager
def rewrite_worktree(repo: Path, start: str) -> Iterator[Path]:
    worktree = git_dir(repo) / REWRITE_WORKTREE
    remove_worktree(repo, worktree)
    gitutil.git("worktree", "add", "--quiet", "--detach", "--force", str(worktree), start, cwd=repo)
    try:
        yield worktree
    finally:
        remove_worktree(repo, worktree)


@dataclass
class Rewriter:
    repo: Path
    ci: config.CIConfig
    sandbox: Sandbox
    timeout: int

    def clean_tree(self, worktree: Path, base: str, original: CommitInfo) -> str:
        gitutil.git("checkout", "--quiet", "--force", "--detach", original.sha, cwd=worktree)
        gitutil.git("clean", "-ffdxq", cwd=worktree)
        files = [p for p in changed_paths(self.repo, base, original.sha, existing_only=True) if self.ci.rewrites(p)]
        if not files:
            return original.tree
        hook_args = ("run", "--color=always", "--config", str(self.repo / config.CONFIG_FILE), "--files", *files)
        with ghactions.group(f"Cleaning {len(files)} file(s) in {original.sha[:12]}"):
            hooks = self.sandbox.run(worktree, hook_args, self.timeout)
        if hooks.timed_out:
            raise RewriteError(f"hooks timed out on {original.sha}")
        gitutil.git("add", "--", *files, cwd=worktree, env=LITERAL_PATHSPECS)
        return gitutil.output("write-tree", cwd=worktree)

    def replay(self, base: str, commits: Sequence[str]) -> str:
        new_parent = base
        expected_parent = base
        with rewrite_worktree(self.repo, base) as worktree:
            for sha in commits:
                original = read_commit(self.repo, sha)
                if original.parents != (expected_parent,):
                    raise RewriteError(f"{sha} is not a linear descendant of {expected_parent}")
                tree = self.clean_tree(worktree, base, original)
                unchanged = tree == original.tree and new_parent == expected_parent
                new_parent = sha if unchanged else commit_tree(self.repo, original, tree, new_parent)
                expected_parent = sha
        return new_parent


def create_bundle(repo: Path, base: str, new_head: str, path: Path) -> None:
    gitutil.git("update-ref", REWRITE_REF, new_head, cwd=repo)
    try:
        gitutil.git("bundle", "create", "--quiet", str(path), REWRITE_REF, f"^{base}", cwd=repo)
    finally:
        gitutil.git("update-ref", "-d", REWRITE_REF, cwd=repo, check=False)


def diff_trees(repo: Path, old: str, new: str) -> bytes:
    return gitutil.git(
        *PLAIN_DIFF_CONFIG, "diff", "--binary", "--no-ext-diff", "--no-textconv", "--no-color", old, new, cwd=repo
    ).stdout


def rewrite_history(
    repo: Path,
    ci: config.CIConfig,
    sandbox: Sandbox,
    *,
    base_sha: str,
    head_sha: str,
    patch: bytes,
    directory: Path,
    timeout: int,
) -> dict[str, Any] | None:
    fixed_tree = tree_with_patch(repo, head_sha, patch)
    if not any(ci.rewrites(p) for p in changed_paths(repo, head_sha, fixed_tree)):
        return None
    if not base_sha:
        raise RewriteError("--base-sha is required to rewrite history")
    base = find_merge_base(repo, base_sha, head_sha)
    commits = linear_commits(repo, base, head_sha)
    new_head = Rewriter(repo, ci, sandbox, timeout).replay(base, commits)
    if new_head == head_sha:
        return None
    outside = [p for p in changed_paths(repo, head_sha, new_head) if not ci.rewrites(p)]
    if outside:
        raise RewriteError(f"rewrite changed paths outside history_rewrite: {', '.join(outside)}")
    create_bundle(repo, base, new_head, directory / BUNDLE_FILE)
    remaining = diff_trees(repo, new_head, fixed_tree)
    if remaining:
        (directory / REMAINING_PATCH_FILE).write_bytes(remaining)
    return {
        "base": base,
        "old_head": head_sha,
        "new_head": new_head,
        "commits": len(commits),
        "bundle": BUNDLE_FILE,
        "remaining_patch": REMAINING_PATCH_FILE if remaining else None,
    }


def discard_rewrite_files(directory: Path) -> None:
    for name in (BUNDLE_FILE, REMAINING_PATCH_FILE):
        with contextlib.suppress(FileNotFoundError):
            (directory / name).unlink()


@dataclass
class Outcome:
    result: str
    log: str = ""
    truncated: bool = False
    message: str = ""
    fixable: bool = False
    clean_after_fix: bool = False
    pr: int = 0
    artifact_dir: str = ""
    rewrite: dict[str, Any] | None = None


def _phase_failure(phase: str, run: HookRun, timeout: int) -> str:
    if run.timed_out:
        return f"{phase} timed out after {timeout}s"
    return f"{phase} failed with exit code {run.returncode}"


def _write_artifact(
    args: argparse.Namespace,
    repo: Path,
    ci: config.CIConfig,
    sandbox: Sandbox,
    head_sha: str,
    patch: bytes,
    clean_after_fix: bool,
) -> dict[str, Any] | None:
    directory = (repo / args.artifact_dir).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / config.PATCH_FILE).write_bytes(patch)
    rewrite = None
    if args.pr and ci.history_rewrite:
        try:
            rewrite = rewrite_history(
                repo,
                ci,
                sandbox,
                base_sha=args.base_sha,
                head_sha=head_sha,
                patch=patch,
                directory=directory,
                timeout=args.run_timeout,
            )
        except (RewriteError, gitutil.GitError, OSError) as e:
            ghactions.warning(f"history rewrite skipped, falling back to a plain autofix commit: {e}")
            discard_rewrite_files(directory)
            rewrite = None
    meta = {
        "version": 1,
        "pr": args.pr,
        "head_sha": head_sha,
        "base_sha": args.base_sha,
        "clean_after_fix": clean_after_fix,
        "rewrite": rewrite,
    }
    (directory / config.META_FILE).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return rewrite


def hook_scope(ci: config.CIConfig, repo: Path, base_sha: str, head_sha: str) -> tuple[str, ...]:
    if not ci.changed_files_only:
        return RUN_ALL_ARGS
    if not base_sha or NULL_SHA.fullmatch(base_sha):
        ghactions.notice("changed_files_only: no base commit to compare with, checking all files")
        return RUN_ALL_ARGS
    try:
        base = find_merge_base(repo, base_sha, head_sha)
    except (RewriteError, gitutil.GitError) as e:
        ghactions.warning(f"changed_files_only: {e}; checking all files")
        return RUN_ALL_ARGS
    ghactions.notice(f"changed_files_only: checking files changed since {base[:12]}")
    return ("run", "--from-ref", base, "--to-ref", head_sha, "--show-diff-on-failure", "--color=always")


def run_hooks(args: argparse.Namespace, repo: Path) -> Outcome:
    try:
        ci, raw = config.load(repo / config.CONFIG_FILE)
    except config.ConfigError as e:
        return Outcome("error", message=str(e))
    try:
        head_sha = gitutil.output("rev-parse", "HEAD", cwd=repo)
        if ci.submodules:
            with ghactions.group("Updating submodules"):
                gitutil.git("submodule", "update", "--init", "--recursive", cwd=repo)
    except gitutil.GitError as e:
        return Outcome("error", message=str(e))
    sandbox = make_sandbox(args, ci, raw, repo)
    with ghactions.group("Installing hooks"):
        install = sandbox.install(repo, args.install_timeout)
    if not install.ok:
        message = _phase_failure("installing hooks", install, args.install_timeout)
        return Outcome("error", log=install.output, truncated=install.truncated, message=message)
    scope = hook_scope(ci, repo, args.base_sha, head_sha)
    first = sandbox.run(repo, scope, args.run_timeout)
    if first.timed_out:
        message = _phase_failure("pre-commit run", first, args.run_timeout)
        return Outcome("error", log=first.output, truncated=first.truncated, message=message)
    if not gitutil.has_tracked_changes(repo):
        return Outcome("passed" if first.ok else "failed", log=first.output, truncated=first.truncated, pr=args.pr)
    patch = gitutil.diff_binary(repo)
    with ghactions.group("Running the hooks again on the fixed files"):
        second = sandbox.run(repo, scope, args.run_timeout)
    outcome = Outcome(
        "failed",
        log=first.output,
        truncated=first.truncated,
        fixable=True,
        clean_after_fix=second.ok,
        pr=args.pr,
        artifact_dir=args.artifact_dir,
    )
    if args.artifact_dir:
        outcome.rewrite = _write_artifact(args, repo, ci, sandbox, head_sha, patch, second.ok)
    return outcome


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE.sub("", text)


def code_fence(text: str) -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def next_step(outcome: Outcome) -> str:
    if outcome.result == "passed":
        return "Nothing to do: every hook passed."
    if outcome.result == "error":
        return "Fix the error above and push again; no autofix will be attempted."
    if not outcome.fixable:
        return "The failing hooks did not modify any files, so there is nothing to autofix. Fix the reported problems and push again."
    after = (
        " Every hook passes once the fixes are applied."
        if outcome.clean_after_fix
        else " Some hooks still fail after the fixes and need manual attention."
    )
    if not outcome.artifact_dir:
        return "Hooks modified files. Run `pre-commit run --all-files` locally and commit the result." + after
    if not outcome.pr:
        return "Fixes are only pushed to pull requests. Run `pre-commit run --all-files` locally and commit the result." + after
    if outcome.rewrite:
        remaining = " and commit the remaining fixes on top" if outcome.rewrite["remaining_patch"] else ""
        return (
            f"The autofix job will rewrite the {outcome.rewrite['commits']} commit(s) of pull request "
            f"#{outcome.pr} so files matching `history_rewrite` are clean in every commit{remaining}." + after
        )
    return (
        f"The autofix job will push the fixes to pull request #{outcome.pr} "
        "(when `autofix_prs` is disabled, comment `cropshare autofix`)." + after
    )


def render_summary(outcome: Outcome) -> str:
    lines = [f"## Cropshare hooks: {outcome.result}", ""]
    if outcome.message:
        lines += [outcome.message, ""]
    log = strip_ansi(outcome.log).rstrip()
    if log:
        shown = log[:SUMMARY_LOG_LIMIT]
        fence = code_fence(shown)
        opening = "<details open>" if outcome.result != "passed" else "<details>"
        lines += [opening, "<summary>pre-commit output</summary>", "", f"{fence}text", shown, fence, "", "</details>", ""]
        if outcome.truncated or len(shown) < len(log):
            lines += ["_Output truncated; the full log is in the job output._", ""]
    lines += ["### What happens next", "", next_step(outcome)]
    return "\n".join(lines)


def encode_fix(directory: Path) -> str:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(p for p in directory.iterdir() if p.is_file()):
            archive.write(path, path.name)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


def fix_output(outcome: Outcome, repo: Path) -> tuple[str, bool]:
    if not (outcome.fixable and outcome.artifact_dir):
        return "", False
    encoded = encode_fix((repo / outcome.artifact_dir).resolve())
    if len(encoded) > FIX_OUTPUT_LIMIT:
        ghactions.warning(
            f"the fix is {len(encoded)} bytes encoded, over the {FIX_OUTPUT_LIMIT} byte limit for job outputs; "
            "run pre-commit locally and push the result"
        )
        return "", True
    return encoded, False


def report(outcome: Outcome, repo: Path) -> None:
    if outcome.result == "error":
        ghactions.error(outcome.message)
    ghactions.add_summary(render_summary(outcome))
    ghactions.set_output("result", outcome.result)
    ghactions.set_output("fixable", outcome.fixable)
    ghactions.set_output("rewrite", outcome.rewrite is not None)
    encoded, too_large = fix_output(outcome, repo)
    ghactions.set_output("fix", encoded)
    ghactions.set_output("fix_too_large", too_large)


def main(args: argparse.Namespace) -> int:
    repo = Path.cwd().resolve()
    outcome = run_hooks(args, repo)
    report(outcome, repo)
    return 0 if outcome.result == "passed" else 1
