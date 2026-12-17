from __future__ import annotations

import base64
import json

import pytest

from cropshare import cli
from cropshare import config
from cropshare import ghactions
from cropshare.github import GitHub
from cropshare.github import GitHubError
from cropshare.github import Response

LOCAL_REPOS = """\
repos:
- repo: local
  hooks:
  - id: tidy
    name: tidy
    entry: tidy
    language: system
"""


def test_defaults_are_cropshare_branded():
    ci, _ = config.parse_text(LOCAL_REPOS)
    assert ci == config.CIConfig()
    assert ci.autofix_commit_msg.startswith("[cropshare]")
    assert ci.autoupdate_commit_msg == "[cropshare] pre-commit autoupdate"


def test_every_pre_commit_ci_key_is_honoured():
    ci, _ = config.parse_text(
        LOCAL_REPOS
        + """\
ci:
  autofix_commit_msg: fix it
  autofix_prs: false
  autoupdate_branch: develop
  autoupdate_commit_msg: bump
  autoupdate_schedule: quarterly
  skip: [tidy]
  submodules: true
  history_rewrite: ['*.ipynb', docs/*.md]
  history_rewrite_notice: false
  changed_files_only: true
  history_rewrite_record_days: 7
  autoupdate: false
"""
    )
    assert ci == config.CIConfig(
        autofix_commit_msg="fix it",
        autofix_prs=False,
        autoupdate_branch="develop",
        autoupdate_commit_msg="bump",
        autoupdate_schedule="quarterly",
        skip=("tidy",),
        submodules=True,
        history_rewrite=("*.ipynb", "docs/*.md"),
        history_rewrite_notice=False,
        changed_files_only=True,
        history_rewrite_record_days=7,
        autoupdate=False,
    )
    assert ci.skip_env == "tidy"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("analysis.ipynb", True),
        ("deep/nested/analysis.ipynb", True),
        ("docs/guide.md", True),
        ("other/guide.md", False),
        ("script.py", False),
    ],
)
def test_history_rewrite_matching(path, expected):
    ci = config.CIConfig(history_rewrite=("*.ipynb", "docs/*.md"))
    assert ci.rewrites(path) is expected


@pytest.mark.parametrize(
    ("ci_block", "message"),
    [
        ("ci: {skip: [nope]}", "unexpected hook ids: nope"),
        ("ci: {autoupdate_schedule: daily}", "autoupdate_schedule"),
        ("ci: {autoupdate_branch: cropshare-update-config}", "cropshare-update-config"),
        ("ci: {history_rewrite: [1]}", "history_rewrite"),
        ("ci: {history_rewrite_notice: maybe}", "history_rewrite_notice"),
        ("ci: {changed_files_only: 1}", "changed_files_only"),
        ("ci: {history_rewrite_record_days: -1}", "history_rewrite_record_days"),
        ("ci: {history_rewrite_record_days: true}", "history_rewrite_record_days"),
        ("ci: {autoupdate: never}", "ci.autoupdate must be true or false"),
        ("ci: {autofix_commit_msg: ''}", "string cannot be empty"),
    ],
)
def test_invalid_configs(ci_block, message):
    with pytest.raises(config.ConfigError, match=message):
        config.parse_text(LOCAL_REPOS + ci_block + "\n")


def test_missing_and_malformed_files(tmp_path):
    with pytest.raises(config.ConfigError, match="not found"):
        config.load(tmp_path / ".pre-commit-config.yaml")
    bad = tmp_path / ".pre-commit-config.yaml"
    bad.write_text("- just\n- a list\n")
    with pytest.raises(config.ConfigError, match="mapping"):
        config.load(bad)


def test_set_output_handles_multiline(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    ghactions.set_output("flag", True)
    ghactions.set_output("msg", "line one\nline two")
    text = out.read_text()
    assert text.startswith("flag=true\n")
    header, *body = text.splitlines()[1:]
    name, delimiter = header.split("<<")
    assert name == "msg"
    assert body == ["line one", "line two", delimiter]


def test_outputs_are_noops_outside_actions(monkeypatch):
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    ghactions.set_output("x", 1)
    ghactions.add_summary("nothing")


def test_config_command_exports_outputs(tmp_path, monkeypatch):
    (tmp_path / ".pre-commit-config.yaml").write_text(LOCAL_REPOS + "ci: {skip: [tidy]}\n")
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.chdir(tmp_path)
    assert cli.main(["config"]) == 0
    assert "skip=tidy\n" in out.read_text()
    assert "autofix_prs=true\n" in out.read_text()


class Recorder:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        return self.responses.pop(0)


def test_request_sends_auth_and_json():
    transport = Recorder([Response(201, {}, b'{"ok": true}')])
    gh = GitHub("tok", transport=transport)
    assert gh.post("repos/o/r/statuses/abc", {"state": "success"}) == {"ok": True}
    method, url, headers, body = transport.calls[0]
    assert (method, url) == ("POST", "https://api.github.com/repos/o/r/statuses/abc")
    assert headers["Authorization"] == "Bearer tok"
    assert json.loads(body) == {"state": "success"}


def test_errors_raise_with_status():
    gh = GitHub("tok", transport=Recorder([Response(404, {}, b"missing")]))
    with pytest.raises(GitHubError) as excinfo:
        gh.get("repos/o/r")
    assert excinfo.value.status == 404


def test_paginate_walks_pages():
    first = [{"n": i} for i in range(100)]
    transport = Recorder([Response(200, {}, json.dumps({"items": first}).encode()), Response(200, {}, b'{"items": [{"n": 100}]}')])
    gh = GitHub("tok", transport=transport)
    assert len(gh.paginate("search", key="items")) == 101
    assert "page=2" in transport.calls[1][1]


def test_file_at_decodes_and_handles_missing():
    content = base64.b64encode(b"repos: []\n").decode()
    transport = Recorder(
        [
            Response(200, {}, json.dumps({"type": "file", "content": content}).encode()),
            Response(404, {}, b""),
        ]
    )
    gh = GitHub("tok", transport=transport)
    assert gh.file_at("o/r", ".pre-commit-config.yaml", "abc") == "repos: []\n"
    assert gh.file_at("o/r", ".pre-commit-config.yaml", "abc") is None


def test_bot_identity():
    gh = GitHub("tok", transport=Recorder([Response(200, {}, b'{"id": 99}')]))
    assert gh.bot_identity("cropshare") == ("cropshare[bot]", "99+cropshare[bot]@users.noreply.github.com")
    assert gh.bot_identity("")[0] == "github-actions[bot]"


def test_git_errors_hide_credentials(tmp_path):
    from cropshare import gitutil

    with pytest.raises(gitutil.GitError) as excinfo:
        gitutil.git(*gitutil.auth_args("sekrit", "https://github.com"), "fetch", "nowhere", cwd=tmp_path)
    message = str(excinfo.value)
    assert "sekrit" not in message
    assert "extraheader" not in message.lower()
    assert message.startswith("git fetch nowhere failed")
