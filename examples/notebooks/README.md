# Notebook example

A ready-to-copy setup that keeps Jupyter notebook outputs out of your git history.

```
examples/notebooks/
├── .github/workflows/cropshare.yml       check and autofix (copy of templates/cropshare.yml)
├── .github/workflows/cropshare-fix.yml   fork fixes, comment commands, autoupdate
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

1. The `pre-commit` job of the `cropshare` check runs nbstripout on every commit, fails, and hands
   the cleaned commits to the `autofix` job of the same run.
2. The `autofix` job verifies them (same number of commits, same authors, dates and messages, only
   `*.ipynb` files changed), records the fix archive in a parentless commit under the hidden ref
   `refs/cropshare/audit/pr-<N>/<old head>` (never on a branch), and force-pushes the cleaned
   commits. The `cropshare/pre-commit` status turns green and no second CI run starts.
3. The `cropshare fix` workflow comments on the pull request with what was rewritten and a link to
   the recorded archive. The record is deleted once the pull request has been closed for
   `history_rewrite_record_days` (30 by default).

Set `history_rewrite_notice: false` under `ci:` to skip the record and the comment.

For a pull request from a fork, the same happens in the `cropshare fix` workflow after the fork's
check fails, and it needs a push token (see [tokens and security](../../docs/tokens-and-security.md)).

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

## Version

The workflow references `cropshareci/hooks` at commit `6731cced98f8865ec46ba0bf3b8a224e4d235335`, the
[v2.3.0](https://github.com/CropshareCI/hooks/releases/tag/v2.3.0) release, so a copy always
runs exactly that code. Dependabot bumps the pin in this repository when a new release comes out;
in your own repository, either let Dependabot do the same or replace the commit with `v2` to follow
the latest 2.x release.
