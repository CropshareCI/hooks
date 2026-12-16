from __future__ import annotations

import base64
import io
import json
import os
import re
import subprocess
import urllib.parse
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from typing import Any

from cropshare.github import GitHub
from cropshare.github import Response

API_URL = "https://api.github.test"
CHECK_WORKFLOW = "cropshareci/hooks/.github/workflows/check.yml"
BLOB_URL = "https://blobs.github.test"


@dataclass
class Call:
    method: str
    path: str
    query: dict[str, str]
    headers: dict[str, str]
    body: bytes | None
    params: dict[str, str] = field(default_factory=dict)

    @property
    def json(self) -> Any:
        return json.loads(self.body) if self.body else None


Handler = Callable[[Call], Any]


@dataclass
class Route:
    method: str
    pattern: re.Pattern[str]
    query: dict[str, str]
    handler: Handler


def _compile(path: str) -> re.Pattern[str]:
    pieces = re.split(r"\{(\w+)\}", path.lstrip("/"))
    regex = "".join(re.escape(p) if i % 2 == 0 else f"(?P<{p}>[^/]+)" for i, p in enumerate(pieces))
    return re.compile(regex)


def _encode(payload: Any) -> bytes:
    if payload is None:
        return b""
    if isinstance(payload, bytes):
        return payload
    return json.dumps(payload).encode()


def make_zip(files: dict[str, bytes | str], *, symlinks: dict[str, str] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
        for name, target in (symlinks or {}).items():
            info = zipfile.ZipInfo(name)
            info.external_attr = 0o120777 << 16
            archive.writestr(info, target)
    return buffer.getvalue()


class FakeGitHub:
    def __init__(self, api_url: str = API_URL) -> None:
        self.api_url = api_url.rstrip("/")
        self.routes: list[Route] = []
        self.calls: list[Call] = []
        self._artifacts: dict[tuple[str, int], list[dict[str, Any]]] = {}
        self._runs: dict[tuple[str, str], list[dict[str, Any]]] = {}
        self._all_runs: dict[str, list[dict[str, Any]]] = {}
        self._next_id = 1000

    def client(self, token: str = "api-token", server_url: str = "https://github.test") -> GitHub:
        return GitHub(token=token, api_url=self.api_url, server_url=server_url, transport=self)

    def route(
        self,
        method: str,
        path: str,
        response: Any = None,
        *,
        status: int = 200,
        query: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        handler: Handler | None = None,
    ) -> None:
        if handler is None:

            def handler(call: Call) -> Response:
                return Response(status, dict(headers or {}), _encode(response))

        self.routes.insert(0, Route(method.upper(), _compile(path), dict(query or {}), handler))

    def _split(self, url: str) -> tuple[str, dict[str, str]]:
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        base = urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        if base.startswith(self.api_url + "/"):
            return base[len(self.api_url) + 1 :], query
        return base, query

    def __call__(self, method: str, url: str, headers: dict[str, str], body: bytes | None) -> Response:
        path, query = self._split(url)
        call = Call(method, path, query, dict(headers), body)
        self.calls.append(call)
        for route in self.routes:
            if route.method != method:
                continue
            match = route.pattern.fullmatch(path)
            if not match or any(query.get(k) != v for k, v in route.query.items()):
                continue
            call.params = match.groupdict()
            result = route.handler(call)
            return result if isinstance(result, Response) else Response(200, {}, _encode(result))
        return Response(404, {}, b'{"message": "Not Found"}')

    def requests(self, method: str, path: str) -> list[Call]:
        pattern = _compile(path)
        return [c for c in self.calls if c.method == method.upper() and pattern.fullmatch(c.path)]

    def new_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def accept_writes(self, repo: str) -> None:
        for path in (
            f"repos/{repo}/statuses/{{sha}}",
            f"repos/{repo}/issues/comments/{{id}}/reactions",
            f"repos/{repo}/issues/{{number}}/comments",
            f"repos/{repo}/commits/{{sha}}/comments",
        ):
            self.route("POST", path, {"id": 1}, status=201)
        self.route("POST", f"repos/{repo}/actions/runs/{{id}}/rerun", None, status=201)

    def add_file(self, repo: str, path: str, text: str, ref: str | None = None) -> None:
        payload = {"type": "file", "encoding": "base64", "content": base64.b64encode(text.encode()).decode()}
        self.route(
            "GET",
            f"repos/{repo}/contents/{urllib.parse.quote(path)}",
            payload,
            query={"ref": ref} if ref else None,
        )

    def add_pull(self, repo: str, number: int, pull: dict[str, Any]) -> None:
        self.route("GET", f"repos/{repo}/pulls/{number}", {"number": number, **pull})

    def add_run(self, repo: str, run_id: int, head_sha: str, *, workflow: str = "cropshare.yml", **fields: Any) -> dict[str, Any]:
        run = {
            "id": run_id,
            "head_sha": head_sha,
            "status": "completed",
            "conclusion": "failure",
            "event": "pull_request",
            "html_url": f"https://github.test/{repo}/actions/runs/{run_id}",
            "created_at": f"2026-12-16T00:00:{run_id % 60:02d}Z",
            "referenced_workflows": [{"path": f"{CHECK_WORKFLOW}@v1", "sha": "0" * 40, "ref": "refs/tags/v1"}],
            **fields,
        }
        self.route("GET", f"repos/{repo}/actions/runs/{run_id}", run)
        self._repository_runs(repo).append(run)
        key = (repo, workflow)
        if key not in self._runs:
            self._runs[key] = []
            runs = self._runs[key]

            def list_runs(call: Call) -> Any:
                sha = call.query.get("head_sha")
                selected = [r for r in runs if sha is None or r["head_sha"] == sha]
                return {"total_count": len(selected), "workflow_runs": list(reversed(selected))}

            self.route("GET", f"repos/{repo}/actions/workflows/{workflow}/runs", handler=list_runs)
        self._runs[key].append(run)
        self._artifact_list(repo, run_id)
        return run

    def _repository_runs(self, repo: str) -> list[dict[str, Any]]:
        if repo not in self._all_runs:
            self._all_runs[repo] = []
            runs = self._all_runs[repo]

            def list_runs(call: Call) -> Any:
                sha = call.query.get("head_sha")
                selected = [r for r in runs if sha is None or r["head_sha"] == sha]
                return {"total_count": len(selected), "workflow_runs": list(reversed(selected))}

            self.route("GET", f"repos/{repo}/actions/runs", handler=list_runs)
        return self._all_runs[repo]

    def _artifact_list(self, repo: str, run_id: int) -> list[dict[str, Any]]:
        key = (repo, run_id)
        if key not in self._artifacts:
            self._artifacts[key] = []
            artifacts = self._artifacts[key]
            self.route(
                "GET",
                f"repos/{repo}/actions/runs/{run_id}/artifacts",
                handler=lambda call: {"total_count": len(artifacts), "artifacts": artifacts},
            )
        return self._artifacts[key]

    def add_artifact(self, repo: str, run_id: int, data: bytes, *, name: str = "cropshare-autofix", **fields: Any) -> int:
        artifact_id = self.new_id()
        self._artifact_list(repo, run_id).append(
            {
                "id": artifact_id,
                "name": name,
                "size_in_bytes": len(data),
                "expired": False,
                "archive_download_url": f"{self.api_url}/repos/{repo}/actions/artifacts/{artifact_id}/zip",
                **fields,
            }
        )
        blob = f"{BLOB_URL}/{artifact_id}.zip"
        self.route("GET", f"repos/{repo}/actions/artifacts/{artifact_id}/zip", None, status=302, headers={"location": blob})
        self.route("GET", blob, data)
        return artifact_id


def git(cwd: Path, *args: str, env: dict[str, str] | None = None, input_bytes: bytes | None = None) -> str:
    proc = subprocess.run(
        ("git", *args),
        cwd=cwd,
        input=input_bytes,
        capture_output=True,
        check=True,
        env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1", **(env or {})},
    )
    return proc.stdout.decode().strip()


class GitServer:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.url = f"file://{root}"

    def path(self, full_name: str) -> Path:
        return self.root / f"{full_name}.git"

    def create(self, full_name: str) -> Path:
        bare = self.path(full_name)
        bare.mkdir(parents=True)
        git(bare, "init", "--quiet", "--bare", "--initial-branch=main")
        return bare

    def ref(self, full_name: str, ref: str) -> str:
        return git(self.path(full_name), "rev-parse", ref)

    def log(self, full_name: str, ref: str, fmt: str = "%H") -> list[str]:
        return git(self.path(full_name), "log", f"--format={fmt}", ref).splitlines()
