from __future__ import annotations

import base64
import json
import subprocess
import urllib.parse
from dataclasses import dataclass
from dataclasses import field
from pathlib import Path
from typing import Any

from cropshare.github import Response

API_URL = "https://api.cropshare.test"


@dataclass
class Call:
    method: str
    path: str
    query: dict[str, str]
    token: str
    body: Any


@dataclass
class FakeGitHub:
    repo: str
    bare: Path
    default_branch: str = "main"
    pulls: list[dict[str, Any]] = field(default_factory=list)
    comments: list[tuple[int, str]] = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)
    user_ids: dict[str, int] = field(default_factory=dict)

    def __call__(self, method: str, url: str, headers: dict[str, str], body: bytes | None) -> Response:
        parts = urllib.parse.urlsplit(url)
        assert url.startswith(API_URL), url
        path = parts.path.strip("/")
        query = dict(urllib.parse.parse_qsl(parts.query))
        token = headers.get("Authorization", "").removeprefix("Bearer ")
        payload = json.loads(body) if body else None
        self.calls.append(Call(method, path, query, token, payload))
        return self.route(method, path, query, payload)

    def calls_to(self, method: str, suffix: str) -> list[Call]:
        return [c for c in self.calls if c.method == method and c.path.endswith(suffix)]

    def git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(("git", *args), cwd=self.bare, capture_output=True, check=check)

    def route(self, method: str, path: str, query: dict[str, str], payload: Any) -> Response:
        prefix = f"repos/{self.repo}"
        if path.startswith("users/") and method == "GET":
            login = urllib.parse.unquote(path.removeprefix("users/"))
            return self.json({"login": login, "id": self.user_ids.get(login, 4242)})
        if path == prefix and method == "GET":
            return self.json({"full_name": self.repo, "default_branch": self.default_branch})
        rest = path.removeprefix(prefix + "/")
        if rest.startswith("contents/") and method == "GET":
            return self.contents(urllib.parse.unquote(rest.removeprefix("contents/")), query.get("ref", ""))
        if rest == "pulls" and method == "GET":
            return self.json(self.matching_pulls(query))
        if rest == "pulls" and method == "POST":
            number = 100 + len(self.pulls)
            pull = {
                "number": number,
                "html_url": f"https://github.test/{self.repo}/pull/{number}",
                "state": "open",
                "head": {"ref": payload["head"], "label": f"{self.owner}:{payload['head']}"},
                "base": {"ref": payload["base"]},
                "title": payload["title"],
                "body": payload["body"],
            }
            self.pulls.append(pull)
            return self.json(pull, 201)
        if rest.startswith("pulls/") and method == "PATCH":
            pull = self.pull(int(rest.removeprefix("pulls/")))
            pull.update(payload)
            return self.json(pull)
        if rest.startswith("issues/") and rest.endswith("/comments") and method == "POST":
            number = int(rest.split("/")[1])
            self.comments.append((number, payload["body"]))
            return self.json({"id": len(self.comments)}, 201)
        if rest.startswith("git/refs/heads/") and method == "DELETE":
            ref = "refs/heads/" + rest.removeprefix("git/refs/heads/")
            if self.git("rev-parse", "--verify", "--quiet", ref, check=False).returncode != 0:
                return self.json({"message": "Reference does not exist"}, 422)
            self.git("update-ref", "-d", ref)
            return Response(204, {}, b"")
        return self.json({"message": "Not Found"}, 404)

    @property
    def owner(self) -> str:
        return self.repo.split("/")[0]

    def matching_pulls(self, query: dict[str, str]) -> list[dict[str, Any]]:
        state = query.get("state", "open")
        head = query.get("head")
        return [
            p
            for p in self.pulls
            if (state == "all" or p["state"] == state) and (not head or p["head"]["label"] == head)
        ]

    def pull(self, number: int) -> dict[str, Any]:
        return next(p for p in self.pulls if p["number"] == number)

    def contents(self, file_path: str, ref: str) -> Response:
        proc = self.git("show", f"{ref}:{file_path}", check=False)
        if proc.returncode != 0:
            return self.json({"message": "Not Found"}, 404)
        content = base64.b64encode(proc.stdout).decode()
        return self.json({"type": "file", "path": file_path, "encoding": "base64", "content": content})

    @staticmethod
    def json(data: Any, status: int = 200) -> Response:
        return Response(status, {"content-type": "application/json"}, json.dumps(data).encode())
