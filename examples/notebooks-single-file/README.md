# Notebook example, single workflow file

The same notebook setup as [`examples/notebooks`](../notebooks/README.md), with everything in one
workflow file instead of two.

```
examples/notebooks-single-file/
├── .github/workflows/cropshare.yml   check, autofix, fork fixes, comments, notices, autoupdate
├── .pre-commit-config.yaml           nbstripout + history_rewrite
└── analysis.ipynb                    sample notebook, stored without outputs
```

## Before you start

The single file uses `pull_request_target` for fork pull requests. GitHub blocks that event in
**public** repositories by default: allow it with an Actions policy (Settings → Actions → Policies;
see [getting started](../../docs/getting-started.md)), or use the two-file
[`examples/notebooks`](../notebooks/README.md) setup instead. Private and internal repositories need
nothing extra.

## Use it

Copy `.github/workflows/cropshare.yml` (a copy of
[`templates/cropshare-single.yml`](../../templates/cropshare-single.yml)) into `.github/workflows/`
of your repository, merge `.pre-commit-config.yaml` into yours, and merge both to the default
branch. Do not also install the two-file templates.

## How the one file is organised

| Job | Runs on | Does |
| --- | --- | --- |
| `check` | `pull_request` from the same repository, `push`, `workflow_dispatch` with task `check` | Runs the hooks read-only, then pushes the fix (including history rewrites) and posts `cropshare/pre-commit`. |
| `fork` | `pull_request_target` from a fork | The same, for fork pull requests: hooks run read-only without secrets or cache, and the fix is pushed to the fork with the push token (unless `CROPSHARE_FORK_AUTOFIX` is `false`). |
| `notice` | after `check` or `fork` failed | Comments on the pull request about any history rewrite record. |
| `fix` | `issue_comment`, `schedule`, `workflow_dispatch` with task `autoupdate` | `cropshare autofix` / `cropshare run` comments, weekly autoupdate and record expiry. |

Every pull request event starts two runs, one for `pull_request` and one for `pull_request_target`;
the one that does not apply finishes straight away with its jobs skipped.

Set the repository or organisation variable `CROPSHARE_FORK_AUTOFIX` to `false` to keep checking
fork pull requests, and posting their status, without ever pushing fixes to them.

What happens to a pull request with notebook outputs is the same as in the two-file setup; see
[`examples/notebooks`](../notebooks/README.md#what-happens-to-a-pull-request) and
[docs/history-rewrite.md](../../docs/history-rewrite.md).

## Version

The workflow references `cropshareci/hooks` at commit `cc9f70b1ec15b40e91a52c19917ca3f9ec13ebe3`, the
[v2.2.0](https://github.com/CropshareCI/hooks/releases/tag/v2.2.0) release, so a copy always
runs exactly that code. Dependabot bumps the pin in this repository when a new release comes out;
in your own repository, either let Dependabot do the same or replace the commit with `v2` to follow
the latest 2.x release.
