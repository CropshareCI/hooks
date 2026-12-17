from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from cropshare import config

ROOT = Path(__file__).resolve().parent.parent
PINNED = re.compile(r"(cropshareci/hooks/\.github/workflows/[a-z]+\.yml)@([0-9a-f]{40})\b")
REFERENCE = re.compile(r"cropshareci/hooks/[^\s@]+@(\S+)")


def unpinned(text: str) -> str:
    return PINNED.sub(lambda m: f"{m.group(1)}@v2", text)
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
    assert unpinned(example.read_text()) == (ROOT / "templates" / name).read_text()


def test_notebook_example_is_stored_without_outputs():
    notebook = json.loads((ROOT / "examples" / "notebooks" / "analysis.ipynb").read_text())
    code_cells = [c for c in notebook["cells"] if c["cell_type"] == "code"]
    assert code_cells
    assert all(c["outputs"] == [] and c["execution_count"] is None for c in code_cells)


def test_single_file_example_matches_the_template():
    example = ROOT / "examples" / "notebooks-single-file" / ".github" / "workflows" / "cropshare.yml"
    assert unpinned(example.read_text()) == (ROOT / "templates" / "cropshare-single.yml").read_text()


def test_single_file_example_shares_the_notebook_setup():
    for name in (config.CONFIG_FILE, "analysis.ipynb"):
        single = ROOT / "examples" / "notebooks-single-file" / name
        assert single.read_text() == (ROOT / "examples" / "notebooks" / name).read_text()


def test_drop_in_example_needs_no_variables():
    import yaml

    path = ROOT / "examples" / "drop-in" / ".github" / "workflows" / "cropshare.yml"
    text = path.read_text()
    assert "vars." not in text
    workflow = yaml.safe_load(text)
    check = workflow["jobs"]["check"]["with"]
    for job in ("fork", "fix"):
        shared = {k: v for k, v in workflow["jobs"][job]["with"].items() if k in check and k != "retrigger"}
        assert shared == {k: check[k] for k in shared}
    assert workflow["jobs"]["fork"]["with"]["push-fixes"] is True


def test_drop_in_example_has_the_same_jobs_as_the_single_file_template():
    import yaml

    drop_in = yaml.safe_load((ROOT / "examples" / "drop-in" / ".github" / "workflows" / "cropshare.yml").read_text())
    single = yaml.safe_load((ROOT / "templates" / "cropshare-single.yml").read_text())
    assert drop_in[True] == single[True]
    assert drop_in["permissions"] == single["permissions"]
    for name, job in single["jobs"].items():
        assert unpinned(drop_in["jobs"][name]["uses"]) == job["uses"]
        assert drop_in["jobs"][name].get("needs") == job.get("needs")
        assert " ".join(drop_in["jobs"][name]["if"].split()) == " ".join(job["if"].split())


@pytest.mark.parametrize("workflow", sorted((ROOT / "examples").glob("*/.github/workflows/*.yml")), ids=lambda p: f"{p.parts[-4]}/{p.name}")
def test_example_workflows_are_pinned_to_one_commit(workflow):
    references = REFERENCE.findall(workflow.read_text())
    assert references
    assert all(re.fullmatch(r"[0-9a-f]{40}", ref) for ref in references)
    assert len(set(references)) == 1


def load_workflow(path):
    import yaml

    return yaml.safe_load(path.read_text())


@pytest.mark.parametrize(
    ("private", "public"),
    [
        (ROOT / "templates" / "cropshare-single-private.yml", ROOT / "templates" / "cropshare-single.yml"),
        (
            ROOT / "examples" / "drop-in-private" / ".github" / "workflows" / "cropshare.yml",
            ROOT / "examples" / "drop-in" / ".github" / "workflows" / "cropshare.yml",
        ),
    ],
    ids=["template", "drop-in"],
)
def test_private_variant_drops_only_pull_request_target(private, public):
    private_workflow = load_workflow(private)
    public_workflow = load_workflow(public)
    assert "pull_request_target" not in private_workflow[True]
    assert {k: v for k, v in public_workflow[True].items() if k != "pull_request_target"} == private_workflow[True]
    assert set(public_workflow["jobs"]) - set(private_workflow["jobs"]) == {"fork"}
    assert private_workflow["jobs"]["notice"]["needs"] == ["check"]
    assert "pull_request_target" not in private.read_text()
    for name in ("check", "fix"):
        assert private_workflow["jobs"][name]["with"] == public_workflow["jobs"][name]["with"]
