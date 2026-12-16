# Configuration

Cropshare hooks is configured in the `ci:` section of `.pre-commit-config.yaml`, in the repository
root. Every key is optional. Workflow-level options (runners, images, timeouts, sandbox, retrigger
policy) are inputs of the reusable workflows instead; see [Workflows](workflows.md).

## Keys

| Key | Type | Default | Behaviour |
| --- | --- | --- | --- |
| `autofix_commit_msg` | non-empty string | `[cropshare] auto fixes from pre-commit hooks`, a blank line, and `for more information, see https://github.com/cropshareci/hooks` | Message of autofix commits, including the commit that carries the remaining fixes after a [history rewrite](history-rewrite.md). |
| `autofix_prs` | boolean | `true` | When `true`, fixes are pushed to pull requests automatically. When `false`, the check still fails and reports the fix, but it is only pushed when someone comments `cropshare autofix`. |
| `autoupdate_branch` | string | `''` | Branch the autoupdate pull request targets. Empty means the repository's default branch. Cannot be `cropshare-update-config` or `pre-commit-ci-update-config`. |
| `autoupdate_commit_msg` | non-empty string | `[cropshare] pre-commit autoupdate` | Message of the autoupdate commit. Its first non-empty line is the pull request title. |
| `autoupdate_schedule` | `weekly`, `monthly` or `quarterly` | `weekly` | How often scheduled autoupdate runs make changes. See [Autoupdate](autoupdate.md#schedule). |
| `skip` | list of strings | `[]` | Hook ids (or aliases) not to run in CI, passed to pre-commit as `SKIP`. Every entry must exist in the configuration. |
| `submodules` | boolean | `false` | Run `git submodule update --init --recursive` before installing and running hooks. |
| `history_rewrite` | list of glob strings | `[]` | Cropshare extension. Files matching these patterns are cleaned in every commit of a pull request instead of in a fix commit on top. See [History rewrite](history-rewrite.md). |

### `autofix_commit_msg`

Used by the autofix job, which reads it through the API from the configuration at the commit that
was checked. The commit is authored and committed by `github-actions[bot]`, or `<app-slug>[bot]`
when a GitHub App is configured.

### `autofix_prs`

With `autofix_prs: false`, the autofix job still posts the `cropshare/pre-commit` status but stops
before pushing, with the notice "autofix_prs is false in .pre-commit-config.yaml; comment
`cropshare autofix` on the pull request to apply the fixes". The comment command applies the fix
regardless of this setting; see [Comment commands](comment-commands.md).

### `autoupdate_branch`

Autoupdate first reads the configuration from the default branch to find this key. When it names
another branch, the configuration is read again from that branch, and its `autoupdate_schedule`
and `autoupdate_commit_msg` apply. The update is made from a clone of that branch, and the pull
request targets it. The scheduled workflow itself always runs from the default branch.

### `skip`

Applies to every hook run in the hooks job, including the second run after fixes and the
per-commit runs of a history rewrite. Entries that do not match any hook `id` or `alias` are a
validation error (`unexpected hook ids: ...`).

### `submodules`

The update runs in the hooks job, which has only a read-only `GITHUB_TOKEN` for the repository, so
submodules that live in other private repositories cannot be fetched. A failed submodule update
gives the result "error" and no autofix.

### `history_rewrite`

A list of shell-style glob patterns. A single string is accepted as a list of one. Empty strings
are rejected. Matching is case-sensitive, and each pattern is tried against the full path and
against the file name, so `*.ipynb` matches notebooks in any directory. `*` also matches `/`, so
`notebooks/*.ipynb` matches `notebooks/2024/a.ipynb` too.

This key is not part of pre-commit.ci's schema. That schema ignores keys it does not know, and
Cropshare validates this one itself.

## Full example

Every key, set to a non-default value:

```yaml
ci:
  autofix_commit_msg: |
    style: apply pre-commit fixes

    Pushed by Cropshare hooks.
  autofix_prs: false
  autoupdate_branch: develop
  autoupdate_commit_msg: 'chore: update pre-commit hooks'
  autoupdate_schedule: monthly
  skip: [mypy]
  submodules: true
  history_rewrite: ['*.ipynb']

repos:
  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: v6.0.0
    hooks:
      - id: trailing-whitespace
      - id: end-of-file-fixer
  - repo: https://github.com/kynan/nbstripout
    rev: 0.9.2
    hooks:
      - id: nbstripout
  - repo: https://github.com/pre-commit/mirrors-mypy
    rev: v1.13.0
    hooks:
      - id: mypy
```

[examples/basic](../examples/basic/.pre-commit-config.yaml) lists every key with its default value.

## Where each key is read

| Reader | Configuration from | Keys used |
| --- | --- | --- |
| Hooks job (`cropshare run`) | The checked-out commit: the pull request head, or the pushed commit | `skip`, `submodules`, `history_rewrite` |
| Autofix job (`cropshare autofix`, also after a `cropshare autofix` comment) | The checked commit, read through the API, never from the handed-over fix | `autofix_prs`, `autofix_commit_msg`, `history_rewrite` |
| Autoupdate job (`cropshare autoupdate`) | The default branch, then `autoupdate_branch` if set | `autoupdate_branch`, `autoupdate_schedule`, `autoupdate_commit_msg` |

## Validation

Validation uses pre-commit.ci's schema (the `pre-commit-ci-config` package), then Cropshare's own
checks for `history_rewrite` and the update branch name. Besides the `ci:` keys, the schema
requires a `repos:` list in which every repository has a `repo` and every hook an `id`.

### How errors surface

- **Hooks job.** `cropshare run` stops before any hook runs and reports the result `error`, with
  an error annotation on the run and the message in the step summary. The job fails, and the
  autofix job posts `cropshare/pre-commit` as `error` on the commit. Nothing is pushed.
- **Autofix job.** If the configuration at the checked commit is invalid, the job stops without
  pushing and logs the error as a notice.
- **Autoupdate job.** The job fails with the error as an annotation and in the step summary.

### Messages

| Problem | Message |
| --- | --- |
| No file | `.pre-commit-config.yaml not found in the repository root` |
| Broken YAML | `.pre-commit-config.yaml: invalid yaml: ...` |
| Top level is not a mapping | `.pre-commit-config.yaml: expected a mapping at the top level` |
| Wrong value for a schema key | `.pre-commit-config.yaml: ==> At Config() ==> At key: ci ==> At CI() ==> At key: autoupdate_schedule =====> Expected one of monthly, quarterly, weekly but got: 'daily'` |
| Unknown id in `skip` | `.pre-commit-config.yaml: ==> At Config() ==> At key: ci ==> At key: skip =====> unexpected hook ids: mypy` |
| Bad `history_rewrite` | `.pre-commit-config.yaml: ci.history_rewrite must be a list of glob patterns` |
| Reserved update branch | `.pre-commit-config.yaml: ci.autoupdate_branch cannot be 'cropshare-update-config'` |

Schema messages span several lines in the log, one per `==>` step.

### Validating locally

Install the `cropshare` command (Python 3.11 or newer) and run `cropshare config` in the repository
root. It prints `.pre-commit-config.yaml: ok` or the error, and exits non-zero on errors.

```bash
python3 -m pip install "cropshare @ git+https://github.com/cropshareci/hooks@v2.0.0"
cropshare config
```

See [CLI](cli.md) for the other subcommands.
