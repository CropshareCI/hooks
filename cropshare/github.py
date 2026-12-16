from __future__ import annotations

import base64
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field
from typing import Any

from cropshare import ghactions

ACTIONS_BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")


@dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body) if self.body else None


Transport = Callable[[str, str, dict[str, str], bytes | None], Response]


class GitHubError(Exception):
    def __init__(self, status: int, method: str, url: str, body: bytes) -> None:
        self.status = status
        self.body = body
        super().__init__(f"{method} {url} -> {status}: {body[:500].decode(errors='replace')}")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def urllib_transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> Response:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with _opener.open(request, timeout=60) as resp:
            return Response(resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read())
    except urllib.error.HTTPError as e:
        return Response(e.code, {k.lower(): v for k, v in e.headers.items()}, e.read())


@dataclass
class GitHub:
    token: str
    api_url: str = "https://api.github.com"
    server_url: str = "https://github.com"
    transport: Transport = field(default=urllib_transport)

    @classmethod
    def from_env(cls, transport: Transport | None = None) -> GitHub:
        token = ghactions.env("CROPSHARE_TOKEN") or ghactions.env("GITHUB_TOKEN")
        return cls(
            token=token,
            api_url=ghactions.env("GITHUB_API_URL", "https://api.github.com").rstrip("/"),
            server_url=ghactions.env("GITHUB_SERVER_URL", "https://github.com").rstrip("/"),
            transport=transport or urllib_transport,
        )

    def _url(self, path: str, params: dict[str, Any] | None = None) -> str:
        url = path if path.startswith(("http://", "https://")) else f"{self.api_url}/{path.lstrip('/')}"
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        return url

    def _headers(self, accept: str) -> dict[str, str]:
        headers = {
            "Accept": accept,
            "User-Agent": "cropshare-ci",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        params: dict[str, Any] | None = None,
        accept: str = "application/vnd.github+json",
        ok: tuple[int, ...] = (200, 201, 202, 204),
    ) -> Response:
        url = self._url(path, params)
        headers = self._headers(accept)
        body = None
        if json_body is not None:
            body = json.dumps(json_body).encode()
            headers["Content-Type"] = "application/json"
        resp = self.transport(method, url, headers, body)
        if resp.status not in ok:
            raise GitHubError(resp.status, method, url, resp.body)
        return resp

    def get(self, path: str, **params: Any) -> Any:
        return self.request("GET", path, params=params or None).json()

    def post(self, path: str, body: Any = None) -> Any:
        return self.request("POST", path, json_body=body if body is not None else {}).json()

    def patch(self, path: str, body: Any) -> Any:
        return self.request("PATCH", path, json_body=body).json()

    def put(self, path: str, body: Any = None) -> Any:
        return self.request("PUT", path, json_body=body if body is not None else {}).json()

    def delete(self, path: str) -> None:
        self.request("DELETE", path)

    def paginate(self, path: str, key: str | None = None, **params: Any) -> list[Any]:
        items: list[Any] = []
        page = 1
        while True:
            data = self.get(path, per_page=100, page=page, **params)
            batch = data[key] if key else data
            items.extend(batch)
            if len(batch) < 100:
                return items
            page += 1

    def download(self, path: str) -> bytes:
        resp = self.request("GET", path, accept="application/vnd.github+json", ok=(200, 302, 307))
        hops = 0
        while resp.status in (302, 307):
            hops += 1
            if hops > 5:
                raise GitHubError(resp.status, "GET", path, b"too many redirects")
            location = resp.headers["location"]
            same_host = urllib.parse.urlsplit(location).netloc == urllib.parse.urlsplit(self.api_url).netloc
            headers = {"User-Agent": "cropshare-ci"}
            if same_host and self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            resp = self.transport("GET", location, headers, None)
            if resp.status not in (200, 302, 307):
                raise GitHubError(resp.status, "GET", location, resp.body)
        return resp.body

    def file_at(self, repo: str, path: str, ref: str) -> str | None:
        try:
            data = self.get(f"repos/{repo}/contents/{urllib.parse.quote(path)}", ref=ref)
        except GitHubError as e:
            if e.status == 404:
                return None
            raise
        if isinstance(data, list) or data.get("type") != "file":
            return None
        return base64.b64decode(data["content"]).decode("utf-8")

    def clone_url(self, full_name: str) -> str:
        return f"{self.server_url}/{full_name}.git"

    def bot_identity(self, app_slug: str | None) -> tuple[str, str]:
        if not app_slug:
            return ACTIONS_BOT
        login = f"{app_slug}[bot]"
        user = self.get(f"users/{urllib.parse.quote(login)}")
        return login, f"{user['id']}+{login}@users.noreply.github.com"
