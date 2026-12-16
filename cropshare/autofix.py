from __future__ import annotations

import argparse
import base64
import binascii
import io
import json
import re
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cropshare import config
from cropshare import ghactions
from cropshare import gitutil
from cropshare.github import GitHub
from cropshare.github import GitHubError

STATUS_CONTEXT = "cropshare/pre-commit"
MAX_ARTIFACT_BYTES = 100 * 1024 * 1024
MAX_ARTIFACT_ENTRIES = 64
MAX_META_BYTES = 64 * 1024
MAX_REWRITE_COMMITS = 250
REWRITE_BUNDLE_FILE = "cropshare-rewrite.bundle"
REMAINING_PATCH_FILE = "cropshare-remaining.patch"
RETRIGGER_POLICIES = ("never", "always")
AUDIT_DIRECTORY = ".cropshare"
AUDIT_REF_PREFIX = "refs/cropshare/audit"
RESULT_STATUSES = {
    "passed": ("success", "pre-commit hooks passed"),
    "failed": ("failure", "pre-commit hooks failed"),
    "error": ("error", "pre-commit hooks could not run"),
}
SIGNATURE_HEADERS = frozenset({b"gpgsig", b"gpgsig-sha256"})
GRAPH_HEADERS = frozenset({b"tree", b"parent"})

_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_ARTIFACT_FILE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,127}")
_DRIVE = re.compile(r"[A-Za-z]:")


class AutofixError(Exception):
    pass


class ArtifactError(AutofixError):
    pass


class RewriteRejected(Exception):
    pass


@dataclass
class AutofixResult:
    pushed: bool
    sha: str
    rewritten: bool
    message: str


@dataclass(frozen=True)
class RewritePlan:
    base: str
    old_head: str
    new_head: str
    commits: int
    bundle: str
    remaining_patch: str | None


@dataclass(frozen=True)
class ArtifactMeta:
    pr: int
    head_sha: str
    base_sha: str
    clean_after_fix: bool
    rewrite: RewritePlan | None


@dataclass(frozen=True)
class Artifact:
    meta: ArtifactMeta
    patch: bytes
    bundle_path: Path | None
    remaining_patch: bytes | None


@dataclass(frozen=True)
class PushTarget:
    repo: str
    ref: str
    token: str
    retriggers: bool


def is_sha(value: object) -> bool:
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _stopped(message: str) -> AutofixResult:
    ghactions.notice(message)
    return AutofixResult(pushed=False, sha="", rewritten=False, message=message)


def _member_parts(info: zipfile.ZipInfo) -> list[str]:
    name = info.filename
    if not name or "\x00" in name or "\\" in name:
        raise ArtifactError(f"artifact entry {name!r} has an invalid name")
    if name.startswith("/") or _DRIVE.match(name):
        raise ArtifactError(f"artifact entry {name!r} is an absolute path")
    parts = name.rstrip("/").split("/") if info.is_dir() else name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ArtifactError(f"artifact entry {name!r} escapes the artifact directory")
    kind = stat.S_IFMT(info.external_attr >> 16)
    if kind == stat.S_IFLNK:
        raise ArtifactError(f"artifact entry {name!r} is a symbolic link")
    if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise ArtifactError(f"artifact entry {name!r} is not a regular file")
    return parts


def extract_artifact(data: bytes, dest: Path, limit: int = MAX_ARTIFACT_BYTES) -> dict[str, Path]:
    if len(data) > limit:
        raise ArtifactError(f"artifact archive is larger than {limit} bytes")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError) as e:
        raise ArtifactError(f"artifact is not a valid zip archive: {e}") from e
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    extracted: dict[str, Path] = {}
    with archive:
        members = archive.infolist()
        if len(members) > MAX_ARTIFACT_ENTRIES:
            raise ArtifactError(f"artifact has more than {MAX_ARTIFACT_ENTRIES} entries")
        planned = [(info, _member_parts(info)) for info in members]
        if sum(info.file_size for info in members) > limit:
            raise ArtifactError(f"artifact content is larger than {limit} bytes")
        written = 0
        try:
            for info, parts in planned:
                target = root.joinpath(*parts)
                if not target.resolve().is_relative_to(root):
                    raise ArtifactError(f"artifact entry {info.filename!r} escapes the artifact directory")
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, open(target, "xb") as sink:
                    while chunk := source.read(1 << 20):
                        written += len(chunk)
                        if written > limit:
                            raise ArtifactError(f"artifact content is larger than {limit} bytes")
                        sink.write(chunk)
                extracted["/".join(parts)] = target
        except ArtifactError:
            raise
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError) as e:
            raise ArtifactError(f"artifact could not be extracted: {e}") from e
    return extracted


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ArtifactError(f"{config.META_FILE}: {message}")


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _artifact_file_name(value: object, field_name: str) -> str:
    _require(
        isinstance(value, str) and _ARTIFACT_FILE_NAME.fullmatch(value) is not None,
        f"rewrite.{field_name} must be a plain file name",
    )
    return value


def _parse_rewrite(raw: object) -> RewritePlan | None:
    if raw is None:
        return None
    _require(isinstance(raw, dict), "rewrite must be an object or null")
    for key in ("base", "old_head", "new_head"):
        _require(is_sha(raw.get(key)), f"rewrite.{key} must be a commit sha")
    commits = raw.get("commits")
    _require(_is_int(commits) and 1 <= commits <= MAX_REWRITE_COMMITS, "rewrite.commits is out of range")
    remaining = raw.get("remaining_patch")
    return RewritePlan(
        base=raw["base"],
        old_head=raw["old_head"],
        new_head=raw["new_head"],
        commits=commits,
        bundle=_artifact_file_name(raw.get("bundle"), "bundle"),
        remaining_patch=None if remaining is None else _artifact_file_name(remaining, "remaining_patch"),
    )


def parse_meta(raw: bytes) -> ArtifactMeta:
    _require(len(raw) <= MAX_META_BYTES, "file is too large")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ArtifactError(f"{config.META_FILE}: invalid json: {e}") from e
    _require(isinstance(data, dict), "expected an object")
    _require(data.get("version") == 1 and _is_int(data.get("version")), "unsupported version")
    pr = data.get("pr", 0)
    _require(_is_int(pr) and 0 <= pr < 2**31, "pr must be a non-negative integer")
    _require(is_sha(data.get("head_sha")), "head_sha must be a commit sha")
    base_sha = data.get("base_sha") or ""
    _require(base_sha == "" or is_sha(base_sha), "base_sha must be a commit sha or empty")
    clean = data.get("clean_after_fix")
    _require(isinstance(clean, bool), "clean_after_fix must be a boolean")
    return ArtifactMeta(
        pr=pr,
        head_sha=data["head_sha"],
        base_sha=base_sha,
        clean_after_fix=clean,
        rewrite=_parse_rewrite(data.get("rewrite")),
    )


def load_artifact(data: bytes, dest: Path) -> Artifact:
    files = extract_artifact(data, dest)
    if config.META_FILE not in files:
        raise ArtifactError(f"artifact has no {config.META_FILE}")
    if config.PATCH_FILE not in files:
        raise ArtifactError(f"artifact has no {config.PATCH_FILE}")
    meta = parse_meta(files[config.META_FILE].read_bytes())
    bundle_path = None
    remaining_patch = None
    if meta.rewrite is not None:
        bundle_path = files.get(meta.rewrite.bundle)
        if bundle_path is None:
            raise ArtifactError(f"artifact has no {meta.rewrite.bundle}")
        if meta.rewrite.remaining_patch is not None:
            remaining_file = files.get(meta.rewrite.remaining_patch)
            if remaining_file is None:
                raise ArtifactError(f"artifact has no {meta.rewrite.remaining_patch}")
            remaining_patch = remaining_file.read_bytes()
    return Artifact(
        meta=meta,
        patch=files[config.PATCH_FILE].read_bytes(),
        bundle_path=bundle_path,
        remaining_patch=remaining_patch,
    )


def post_status(gh: GitHub, repo: str, sha: str, state: str, description: str, target_url: str = "") -> None:
    body = {"state": state, "context": STATUS_CONTEXT, "description": description[:140]}
    if target_url:
        body["target_url"] = target_url
    gh.post(f"repos/{repo}/statuses/{sha}", body)


def head_config(gh: GitHub, repo: str, sha: str) -> config.CIConfig | str:
    text = gh.file_at(repo, config.CONFIG_FILE, sha)
    if text is None:
        return f"{config.CONFIG_FILE} not found at {sha}"
    try:
        ci, _ = config.parse_text(text)
    except config.ConfigError as e:
        return str(e)
    return ci


def push_target(
    gh: GitHub,
    repo: str,
    pull: dict[str, Any],
    push_token: str,
    retrigger: str,
    allow_fork: bool = True,
) -> PushTarget | str:
    head = pull.get("head") or {}
    head_repo = head.get("repo")
    if not head_repo or not head_repo.get("full_name"):
        return "the pull request's head repository no longer exists"
    full_name = head_repo["full_name"]
    ref = head.get("ref") or ""
    if not ref:
        return "the pull request has no head branch"
    if full_name.lower() != repo.lower():
        if not allow_fork:
            return "fixes for fork pull requests are pushed by the cropshare fix workflow once this check completes"
        if not pull.get("maintainer_can_modify"):
            return f"{full_name} does not allow edits from maintainers, so fixes cannot be pushed"
        if not push_token:
            return "pushing to a fork needs a push token (CROPSHARE_PUSH_TOKEN)"
        return PushTarget(full_name, ref, push_token, True)
    if retrigger == "always" and push_token:
        return PushTarget(full_name, ref, push_token, True)
    return PushTarget(full_name, ref, gh.token, False)


def _git_text(work: Path, *args: str, env: dict[str, str] | None = None) -> str:
    return gitutil.git(*args, cwd=work, env=env).stdout.decode().strip()


def _commit_exists(work: Path, sha: str) -> bool:
    return gitutil.git("cat-file", "-e", f"{sha}^{{commit}}", cwd=work, check=False).returncode == 0


def _is_ancestor(work: Path, ancestor: str, descendant: str) -> bool:
    return gitutil.git("merge-base", "--is-ancestor", ancestor, descendant, cwd=work, check=False).returncode == 0


def _linear_commits(work: Path, base: str, tip: str) -> list[tuple[str, str]]:
    lines = _git_text(work, "rev-list", "--reverse", "--topo-order", "--parents", f"{base}..{tip}").splitlines()
    commits: list[tuple[str, str]] = []
    for line in lines:
        shas = line.split()
        if len(shas) != 2:
            raise RewriteRejected(f"{shas[0] if shas else tip} is not a single-parent commit")
        sha, parent = shas
        if commits and parent != commits[-1][0]:
            raise RewriteRejected(f"{sha} does not follow {commits[-1][0]}")
        commits.append((sha, parent))
        if len(commits) > MAX_REWRITE_COMMITS:
            raise RewriteRejected(f"more than {MAX_REWRITE_COMMITS} commits between {base} and {tip}")
    return commits


def _commit_identity(work: Path, sha: str) -> tuple[list[tuple[bytes, bytes]], bytes]:
    raw = gitutil.git("cat-file", "commit", sha, cwd=work).stdout
    header, _, message = raw.partition(b"\n\n")
    fields: list[tuple[bytes, bytes]] = []
    for line in header.split(b"\n"):
        if line.startswith(b" ") and fields:
            key, value = fields[-1]
            fields[-1] = (key, value + b"\n" + line)
            continue
        key, _, value = line.partition(b" ")
        fields.append((key, value))
    kept = [(k, v) for k, v in fields if k not in GRAPH_HEADERS and k not in SIGNATURE_HEADERS]
    return kept, message


def _changed_paths(work: Path, old: str, new: str) -> list[str]:
    raw = gitutil.git("diff-tree", "-r", "-z", "--no-renames", "--name-only", old, new, cwd=work).stdout
    return [p.decode("utf-8", "surrogateescape") for p in raw.split(b"\x00") if p]


def patched_tree(work: Path, commit: str, patch: bytes) -> str:
    with tempfile.TemporaryDirectory(prefix="cropshare-index-") as index_dir:
        env = {"GIT_INDEX_FILE": str(Path(index_dir) / "index")}
        gitutil.git("read-tree", commit, cwd=work, env=env)
        gitutil.git("apply", "--cached", "--whitespace=nowarn", "-", cwd=work, env=env, input_bytes=patch)
        return _git_text(work, "write-tree", env=env)


def _reset(work: Path, sha: str) -> None:
    gitutil.git("checkout", "--quiet", "--force", "--detach", sha, cwd=work)
    gitutil.git("clean", "-fdxq", cwd=work)


def _ensure_commit(gh: GitHub, work: Path, clone_url: str, sha: str) -> None:
    if _commit_exists(work, sha):
        return
    gitutil.git(
        *gitutil.auth_args(gh.token, gh.server_url),
        "fetch",
        "--quiet",
        "--no-tags",
        "--depth=1",
        clone_url,
        sha,
        cwd=work,
        check=False,
    )
    if not _commit_exists(work, sha):
        raise RewriteRejected(f"rewrite base {sha} could not be fetched")


def verify_rewrite(
    gh: GitHub,
    work: Path,
    *,
    clone_url: str,
    artifact: Artifact,
    ci: config.CIConfig,
    expected_sha: str,
    pull_commits: int,
) -> RewritePlan:
    plan = artifact.meta.rewrite
    if plan is None or artifact.bundle_path is None:
        raise RewriteRejected("the artifact has no rewrite")
    if plan.old_head != expected_sha:
        raise RewriteRejected(f"rewrite old_head {plan.old_head} is not the pull request head {expected_sha}")
    _ensure_commit(gh, work, clone_url, plan.base)
    if not _is_ancestor(work, plan.base, plan.old_head):
        raise RewriteRejected(f"rewrite base {plan.base} is not an ancestor of {plan.old_head}")
    original = _linear_commits(work, plan.base, plan.old_head)
    if not original or len(original) != plan.commits:
        raise RewriteRejected(f"{plan.base}..{plan.old_head} has {len(original)} commits, not {plan.commits}")
    if pull_commits and len(original) > pull_commits:
        raise RewriteRejected(f"the rewrite covers {len(original)} commits but the pull request has {pull_commits}")
    unbundle = gitutil.git("bundle", "unbundle", str(artifact.bundle_path), cwd=work, check=False)
    if unbundle.returncode != 0:
        raise RewriteRejected(f"the bundle is invalid: {unbundle.stderr.decode(errors='replace').strip()}")
    if not _commit_exists(work, plan.new_head):
        raise RewriteRejected(f"the bundle does not contain {plan.new_head}")
    rewritten = _linear_commits(work, plan.base, plan.new_head)
    if len(rewritten) != len(original):
        raise RewriteRejected(f"{plan.base}..{plan.new_head} has {len(rewritten)} commits, not {len(original)}")
    if rewritten[0][1] != original[0][1]:
        raise RewriteRejected(f"the first rewritten commit's parent is {rewritten[0][1]}, not {original[0][1]}")
    for (old_sha, _), (new_sha, _) in zip(original, rewritten, strict=True):
        if _commit_identity(work, old_sha) != _commit_identity(work, new_sha):
            raise RewriteRejected(f"{new_sha} does not keep the author, committer, dates and message of {old_sha}")
        outside = [p for p in _changed_paths(work, old_sha, new_sha) if not ci.rewrites(p)]
        if outside:
            raise RewriteRejected(f"{new_sha} changes {outside[0]!r}, which does not match ci.history_rewrite")
    return plan


def apply_rewrite(
    gh: GitHub,
    work: Path,
    *,
    clone_url: str,
    artifact: Artifact,
    ci: config.CIConfig,
    expected_sha: str,
    pull_commits: int,
    bot: tuple[str, str],
) -> str:
    try:
        plan = verify_rewrite(
            gh,
            work,
            clone_url=clone_url,
            artifact=artifact,
            ci=ci,
            expected_sha=expected_sha,
            pull_commits=pull_commits,
        )
        gitutil.git("checkout", "--quiet", "--force", "--detach", plan.new_head, cwd=work)
        if artifact.remaining_patch:
            try:
                gitutil.apply_patch(work, artifact.remaining_patch)
            except gitutil.GitError as e:
                raise RewriteRejected(f"{REMAINING_PATCH_FILE} does not apply: {e}") from e
            if gitutil.has_tracked_changes(work):
                gitutil.commit(work, ci.autofix_commit_msg, *bot)
        try:
            expected_tree = patched_tree(work, plan.old_head, artifact.patch)
        except gitutil.GitError as e:
            raise RewriteRejected(f"{config.PATCH_FILE} does not apply to {plan.old_head}: {e}") from e
        final_tree = _git_text(work, "rev-parse", "HEAD^{tree}")
        if final_tree != expected_tree:
            raise RewriteRejected("the rewritten history does not end with the same content as the fix")
        new_head = _git_text(work, "rev-parse", "HEAD")
        if new_head == expected_sha:
            raise RewriteRejected("the rewrite changes nothing")
        return new_head
    except gitutil.GitError as e:
        raise RewriteRejected(str(e)) from e


def commit_patch(work: Path, patch: bytes, message: str, bot: tuple[str, str]) -> str | None:
    try:
        gitutil.apply_patch(work, patch)
    except gitutil.GitError as e:
        raise AutofixError(f"{config.PATCH_FILE} does not apply to the pull request head: {e}") from e
    if not gitutil.has_tracked_changes(work):
        return None
    return gitutil.commit(work, message, *bot)


def _push(gh: GitHub, work: Path, target: PushTarget, lease: str = "", source: str = "HEAD") -> None:
    flags = (f"--force-with-lease=refs/heads/{target.ref}:{lease}",) if lease else ()
    gitutil.git(
        *gitutil.auth_args(target.token, gh.server_url),
        "push",
        "--quiet",
        *flags,
        gh.clone_url(target.repo),
        f"{source}:refs/heads/{target.ref}",
        cwd=work,
    )


def audit_path(parent: str) -> str:
    return f"{AUDIT_DIRECTORY}/autofix-{parent[:12]}.zip"


def audit_ref(number: int, parent: str) -> str:
    return f"{AUDIT_REF_PREFIX}/pr-{number}/{parent}"


def audit_commit(work: Path, parent: str, archive: bytes, bot: tuple[str, str]) -> str:
    path = audit_path(parent)
    blob = gitutil.git("hash-object", "-w", "--stdin", cwd=work, input_bytes=archive).stdout.decode().strip()
    with tempfile.TemporaryDirectory(prefix="cropshare-audit-") as tmp:
        index = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
        gitutil.git("read-tree", parent, cwd=work, env=index)
        gitutil.git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", cwd=work, env=index)
        tree = gitutil.git("write-tree", cwd=work, env=index).stdout.decode().strip()
    name, email = bot
    identity = {
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name,
        "GIT_COMMITTER_EMAIL": email,
    }
    message = (
        f"[cropshare] record the autofix for {parent[:12]}\n\n"
        f"Adds {path}, the fix archive Cropshare applied when it rewrote the pull request\n"
        f"history that ended at {parent}. Kept under {AUDIT_REF_PREFIX}, not on any branch.\n"
    )
    return gitutil.git(
        "commit-tree", tree, "-p", parent, cwd=work, env=identity, input_bytes=message.encode()
    ).stdout.decode().strip()


def record_audit(
    gh: GitHub, work: Path, repo: str, number: int, parent: str, archive: bytes, bot: tuple[str, str]
) -> str:
    try:
        record = audit_commit(work, parent, archive, bot)
        gitutil.git(
            *gitutil.auth_args(gh.token, gh.server_url),
            "push",
            "--quiet",
            "--force",
            gh.clone_url(repo),
            f"{record}:{audit_ref(number, parent)}",
            cwd=work,
        )
    except gitutil.GitError as e:
        ghactions.warning(f"could not record the fix archive under {AUDIT_REF_PREFIX}: {e}")
        return ""
    return record


def notice_body(
    gh: GitHub, repo: str, *, number: int, commits: int, old_head: str, new_head: str, ref: str, record: str
) -> str:
    lines = [
        f"Cropshare rewrote the {commits} commit(s) of #{number} so files matching `history_rewrite` "
        "are clean in every commit.",
        "",
        "| | Head |",
        "| --- | --- |",
        f"| Before | `{old_head[:12]}` |",
        f"| After | `{new_head[:12]}` |",
        "",
    ]
    if record:
        archive = f"{gh.server_url}/{repo}/blob/{record}/{audit_path(old_head)}"
        lines += [
            f"The fix that was applied is recorded in [`{record[:12]}`]({gh.server_url}/{repo}/commit/{record}) "
            f"([archive]({archive}), ref `{audit_ref(number, old_head)}`), outside every branch.",
            "",
        ]
    lines += [
        f"If you have this branch checked out, reset it to the rewritten one: "
        f"`git fetch && git reset --hard @{{u}}` (this drops local commits you have not pushed).",
        "",
        "The original commits still exist on GitHub; the rewrite cleans the branch history, it does not "
        "remove data from GitHub.",
    ]
    return "\n".join(lines)


def post_notice(gh: GitHub, repo: str, sha: str, body: str) -> bool:
    try:
        gh.post(f"repos/{repo}/commits/{sha}/comments", {"body": body})
    except GitHubError as e:
        ghactions.warning(f"could not comment on {sha}: {e}")
        return False
    return True


def _valid_branch(work: Path, ref: str) -> bool:
    return gitutil.git("check-ref-format", f"refs/heads/{ref}", cwd=work, check=False).returncode == 0


def apply(
    gh: GitHub,
    repo: str,
    *,
    data: bytes,
    expected_sha: str,
    pr: int = 0,
    force: bool = False,
    app_slug: str = "",
    push_token: str = "",
    retrigger: str = "never",
    run_url: str = "",
    allow_fork: bool = True,
) -> AutofixResult:
    if not is_sha(expected_sha):
        raise AutofixError(f"expected sha {expected_sha!r} is not a commit sha")
    if retrigger not in RETRIGGER_POLICIES:
        raise AutofixError(f"unknown retrigger policy {retrigger!r}")
    with tempfile.TemporaryDirectory(prefix="cropshare-autofix-") as tmp:
        tmp_path = Path(tmp)
        artifact = load_artifact(data, tmp_path / "artifact")
        if artifact.meta.head_sha != expected_sha:
            return _stopped(f"the fix was made for {artifact.meta.head_sha}, not {expected_sha}")
        number = pr or artifact.meta.pr
        if number <= 0:
            return _stopped("the run is not for a pull request")
        if pr and artifact.meta.pr and artifact.meta.pr != pr:
            return _stopped(f"the fix was made for pull request #{artifact.meta.pr}, not #{pr}")
        pull = gh.get(f"repos/{repo}/pulls/{number}")
        if pull.get("state") != "open":
            return _stopped(f"pull request #{number} is not open")
        if (pull.get("head") or {}).get("sha") != expected_sha:
            return _stopped(f"pull request #{number} has moved past {expected_sha}")
        ci = head_config(gh, repo, expected_sha)
        if isinstance(ci, str):
            return _stopped(ci)
        if not force and not ci.autofix_prs:
            return _stopped(
                "autofix_prs is false in .pre-commit-config.yaml; "
                "comment `cropshare autofix` on the pull request to apply the fixes"
            )
        target = push_target(gh, repo, pull, push_token, retrigger, allow_fork)
        if isinstance(target, str):
            return _stopped(target)
        bot = gh.bot_identity(app_slug)
        work = tmp_path / "repo"
        clone_url = gh.clone_url(repo)
        pull_commits = pull.get("commits") if _is_int(pull.get("commits")) else 0
        head = gitutil.fetch_checkout(
            work,
            clone_url,
            expected_sha,
            token=gh.token,
            server_url=gh.server_url,
            depth=max(pull_commits, 0) + 1,
        )
        if head != expected_sha:
            raise AutofixError(f"fetched {head}, expected {expected_sha}")
        if not _valid_branch(work, target.ref):
            return _stopped(f"{target.ref!r} is not a valid branch name")
        if not force and gitutil.head_author_email(work).lower() == bot[1].lower():
            return _stopped(f"the head commit was made by {bot[0]}; not fixing again to avoid a loop")
        new_sha = ""
        rewritten = False
        if artifact.meta.rewrite is not None and ci.history_rewrite:
            try:
                new_sha = apply_rewrite(
                    gh,
                    work,
                    clone_url=clone_url,
                    artifact=artifact,
                    ci=ci,
                    expected_sha=expected_sha,
                    pull_commits=pull_commits,
                    bot=bot,
                )
                rewritten = True
            except RewriteRejected as e:
                ghactions.warning(f"history rewrite rejected, adding a fix commit instead: {e}")
                _reset(work, expected_sha)
        record = ""
        if rewritten:
            if ci.history_rewrite_notice:
                record = record_audit(gh, work, repo, number, expected_sha, data, bot)
            _push(gh, work, target, lease=expected_sha)
        else:
            committed = commit_patch(work, artifact.patch, ci.autofix_commit_msg, bot)
            if committed is None:
                return _stopped(f"{config.PATCH_FILE} changes nothing")
            new_sha = committed
            _push(gh, work, target)
    if rewritten and ci.history_rewrite_notice:
        body = notice_body(
            gh,
            repo,
            number=number,
            commits=artifact.meta.rewrite.commits if artifact.meta.rewrite else 0,
            old_head=expected_sha,
            new_head=new_sha,
            ref=target.ref,
            record=record,
        )
        post_notice(gh, repo, new_sha, body)
    how = "rewrote the pull request history" if rewritten else "pushed a fix commit"
    message = f"{how} to {target.repo}:{target.ref} ({new_sha})"
    if not target.retriggers:
        if artifact.meta.clean_after_fix:
            post_status(gh, repo, new_sha, "success", "pre-commit hooks pass after autofix", run_url)
        else:
            post_status(gh, repo, new_sha, "failure", "pre-commit hooks still fail after autofix", run_url)
    return AutofixResult(pushed=True, sha=new_sha, rewritten=rewritten, message=message)


def _report(result: AutofixResult | None, lines: list[str]) -> None:
    ghactions.set_output("pushed", bool(result and result.pushed))
    ghactions.set_output("sha", result.sha if result else "")
    ghactions.set_output("rewritten", bool(result and result.rewritten))
    ghactions.add_summary("\n".join(["## Cropshare autofix", "", *lines]))


def decode_fix(encoded: str) -> bytes:
    try:
        return base64.b64decode(encoded.strip(), validate=True)
    except (binascii.Error, ValueError) as e:
        raise ArtifactError(f"the fix is not valid base64: {e}") from e


def post_result_status(gh: GitHub, repo: str, sha: str, result: str, run_url: str) -> str:
    if result not in RESULT_STATUSES or not is_sha(sha):
        return ""
    state, description = RESULT_STATUSES[result]
    try:
        post_status(gh, repo, sha, state, description, run_url)
    except GitHubError as e:
        if e.status not in (403, 404):
            raise
        ghactions.warning(f"could not post {STATUS_CONTEXT} (the token is read-only, as for fork pull requests)")
        return ""
    return f"Posted `{STATUS_CONTEXT}` for `{sha}` ({state})."


def this_run_url(gh: GitHub, repo: str) -> str:
    run_id = ghactions.env("GITHUB_RUN_ID")
    return f"{gh.server_url}/{repo}/actions/runs/{run_id}" if run_id else ""


def main(args: argparse.Namespace) -> int:
    gh = GitHub.from_env()
    repo = ghactions.repository()
    lines: list[str] = []
    run_url = args.run_url or this_run_url(gh, repo)
    try:
        posted = post_result_status(gh, repo, args.expected_sha, args.result, run_url)
        if posted:
            lines.append(posted)
        encoded = ghactions.env(args.fix_env) if args.fix_env else ""
        if not encoded:
            if ghactions.env("CROPSHARE_FIX_TOO_LARGE") == "true":
                lines.append("The fix was too large to hand over between jobs; run pre-commit locally and push.")
            else:
                lines.append("Nothing to fix.")
            _report(None, lines)
            return 0
        if not args.pr:
            lines.append("Fixes are only pushed to pull requests.")
            _report(None, lines)
            return 0
        push_token = ghactions.env(args.push_token_env) if args.push_token_env else ""
        result = apply(
            gh,
            repo,
            data=decode_fix(encoded),
            expected_sha=args.expected_sha,
            pr=args.pr,
            force=args.force,
            app_slug=args.app_slug,
            push_token=push_token,
            retrigger=args.retrigger,
            run_url=run_url,
            allow_fork=ghactions.event_name() != "pull_request",
        )
    except (AutofixError, GitHubError, gitutil.GitError) as e:
        ghactions.error(str(e))
        lines.append(f"Autofix failed: {e}")
        _report(None, lines)
        return 1
    lines.append(f"{'Pushed' if result.pushed else 'Not pushed'}: {result.message}")
    _report(result, lines)
    return 0
