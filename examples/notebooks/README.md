# Notebook example

A ready-to-copy setup that keeps Jupyter notebook outputs out of your git history.

```
examples/notebooks/
├── .github/workflows/cropshare.yml       check workflow (copy of templates/cropshare.yml)
├── .github/workflows/cropshare-fix.yml   autofix, comment commands, autoupdate
├── .pre-commit-config.yaml               nbstripout + history_rewrite
└── analysis.ipynb                        sample notebook, stored without outputs
```

## Use it

Copy the two workflow files into `.github/workflows/` of your repository and merge
`.pre-commit-config.yaml` into yours. Both workflow files must be on the default branch. No other
setup is needed: the workflows run on GitHub-hosted `ubuntu-latest` unless you set
`CROPSHARE_RUNS_ON` (see [runners](../../docs/runners.md)).

The part that makes this a notebook setup is in `.pre-commit-config.yaml`:

```yaml
ci:
  history_rewrite: ['*.ipynb']

repos:
  - repo: https://github.com/kynan/nbstripout
    rev: 0.9.2
    hooks:
      - id: nbstripout
```

`nbstripout` clears outputs and execution counts. `history_rewrite` tells Cropshare that when this
hook changes a notebook in a pull request, it should rewrite the pull request's commits instead of
adding a fix commit on top.

## What happens to a pull request

Someone opens a pull request with two commits, each saving `analysis.ipynb` with its outputs:

| Commit | Author | Notebook outputs |
| --- | --- | --- |
| Add analysis notebook | you | 1 |
| Rework analysis | you | 1 |

1. The `cropshare` check runs nbstripout, fails, and uploads the cleaned commits as an artifact.
2. The `cropshare fix` workflow verifies them (same number of commits, same authors, dates and
   messages, only `*.ipynb` files changed) and force-pushes them to the pull request branch.
3. The `cropshare/pre-commit` status on the new head turns green. No second CI run starts.

Afterwards the pull request has the same two commits, rewritten:

| Commit | Author | Notebook outputs |
| --- | --- | --- |
| Add analysis notebook | you | 0 |
| Rework analysis | you | 0 |

Fixes to other files, such as trailing whitespace, are added as a separate
`[cropshare] auto fixes from pre-commit hooks` commit, because they are not covered by
`history_rewrite`. Once merged, no commit on your default branch contains the outputs.

Run the notebook locally as normal; outputs only matter when they are committed. To strip them
before committing as well, install the hook locally with `pre-commit install`.

More detail, including the limits (linear history only, at most 250 commits, GPG signatures are not
kept), is in [docs/history-rewrite.md](../../docs/history-rewrite.md).
