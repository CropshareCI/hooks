from __future__ import annotations

import json
from pathlib import Path

import pytest

from cropshare import config

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = sorted(p.parent for p in (ROOT / "examples").glob("*/.pre-commit-config.yaml"))


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda p: p.name)
def test_example_config_is_valid(example):
    config.load(example / config.CONFIG_FILE)


def test_notebook_example_rewrites_notebooks():
    ci, raw = config.load(ROOT / "examples" / "notebooks" / config.CONFIG_FILE)
    assert ci.rewrites("analysis.ipynb")
    assert "nbstripout" in {hook["id"] for repo in raw["repos"] for hook in repo["hooks"]}


@pytest.mark.parametrize("name", ["cropshare.yml", "cropshare-fix.yml"])
def test_notebook_example_workflows_match_templates(name):
    example = ROOT / "examples" / "notebooks" / ".github" / "workflows" / name
    assert example.read_text() == (ROOT / "templates" / name).read_text()


def test_notebook_example_is_stored_without_outputs():
    notebook = json.loads((ROOT / "examples" / "notebooks" / "analysis.ipynb").read_text())
    code_cells = [c for c in notebook["cells"] if c["cell_type"] == "code"]
    assert code_cells
    assert all(c["outputs"] == [] and c["execution_count"] is None for c in code_cells)


def test_single_file_example_matches_the_template():
    example = ROOT / "examples" / "notebooks-single-file" / ".github" / "workflows" / "cropshare.yml"
    assert example.read_text() == (ROOT / "templates" / "cropshare-single.yml").read_text()


def test_single_file_example_shares_the_notebook_setup():
    for name in (config.CONFIG_FILE, "analysis.ipynb"):
        single = ROOT / "examples" / "notebooks-single-file" / name
        assert single.read_text() == (ROOT / "examples" / "notebooks" / name).read_text()
