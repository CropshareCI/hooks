# Configuration

Cropshare hooks is configured in the `ci:` section of `.pre-commit-config.yaml`, in the repository
root. Every key is optional. Workflow-level options (runners, images, timeouts, sandbox, retrigger
policy) are inputs of the reusable workflows instead; see [Workflows](workflows.md).

## Keys

| Key | Type | Default | Behaviour |
| --- | --- | --- | --- |
| `autofix_commit_msg` | non-empty string | `[cropshare] auto fixes from pre-commit hooks`, a blank line, and `for more information, see https://github.com/cropshareci/hooks` | Message of autofix commits, including the commit that carries the remaining fixes after a [history rewrite](history-rewrite.md). |
| `autofix_prs` | boolean | `true` | When `true`, fixes are pushed to pull requests automatically. When `false`, the check still fails and reports the fix, but it is only pushed when someone comments `cropshare autofix`. |
| `autoupdate` | boolean | `true` | Cropshare extension, from the release after v2.2.0. `false` turns scheduled autoupdate off; manual runs still update the hooks. See [`autoupdate`](#autoupdate). |
| `autoupdate_branch` | string | `''` | Branch the autoupdate pull request targets. Empty means the repository's default branch. Cannot be `cropshare-update-config` or `pre-commit-ci-update-config`. |
| `autoupdate_commit_msg` | non-empty string | `[cropshare] pre-commit autoupdate` | Message of the autoupdate commit. Its first non-empty line is the pull request title. |
| `autoupdate_schedule` | `weekly`, `monthly` or `quarterly` | `weekly` | How often scheduled autoupdate runs make changes. See [Autoupdate](autoupdate.md#schedule). |
| `skip` | list of strings | `[]` | Hook ids (or aliases) not to run in CI, passed to pre-commit as `SKIP`. Every entry must exist in the configuration. |
| `submodules` | boolean | `false` | Run `git submodule update --init --recursive` before installing and running hooks. |
| `history_rewrite` | list of glob strings | `[]` | Cropshare extension. Files matching these patterns are cleaned in every commit of a pull request instead of in a fix commit on top. See [History rewrite](history-rewrite.md). |
| `history_rewrite_notice` | boolean | `true` | Cropshare extension. After a history rewrite, record the fix archive under a hidden ref and comment on the pull request. `false` turns off both; the rewrite still happens. |
| `history_rewrite_record_days` | whole number, 0 or more | `30` | Cropshare extension. How many days after a pull request is closed or merged its history rewrite records are deleted. Read from the default branch. See [`history_rewrite_record_days`](#history_rewrite_record_days). |
| `changed_files_only` | boolean | `false` | Cropshare extension. When `true`, every hook runs only on the files changed since the merge base instead of on all files. See [`changed_files_only`](#changed_files_only). |

### `autofix_commit_msg`

Used by the autofix job, which reads it through the API from the configuration at the commit that
was checked. The commit is authored and committed by `github-actions[bot]`, or `<app-slug>[bot]`
when a GitHub App is configured.

### `autofix_prs`

With `autofix_prs: false`, the autofix job still posts the `cropshare/pre-commit` status but stops
before pushing, with the notice "autofix_prs is false in .pre-commit-config.yaml; comment
`cropshare autofix` on the pull request to apply the fixes". The comment command applies the fix
regardless of this setting; see [Comment commands](comment-commands.md).

### `autoupdate`

`true` or `false`, default `true`, available from the release after v2.2.0. With `false`, the
autoupdate job reads the configuration (from the default branch, then from `autoupdate_branch` if
set), and on a scheduled run stops with the notice "scheduled autoupdate is turned off
(ci.autoupdate: false); run it manually to update the hooks" before the schedule check. Manual runs
(`workflow_dispatch` of the fix workflow, or task `autoupdate` with the single file) still update
the hooks. Record clean-up and every other job of
the fix workflow are unaffected. The fix workflow's `autoupdate` input skips the scheduled job
instead; see [Autoupdate](autoupdate.md#turning-autoupdate-off).

This key is not part of pre-commit.ci's schema, which has no way to turn scheduled autoupdate off;
Cropshare validates it itself. A value other than a boolean is an error.

#### Using Renovate or Dependabot instead

If another tool already keeps hook revisions current, set `autoupdate: false` so that two tools do
not open competing pull requests. Renovate updates the `rev:` of the hooks in
`.pre-commit-config.yaml` once its `pre-commit` manager is enabled in `renovate.json`:

```json
{
  "pre-commit": {
    "enabled": true
  }
}
```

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

### `history_rewrite_notice`

`true` or `false`, default `true`. Any other value, including a quoted string such as `'false'`, is
a validation error. It only matters when a history rewrite is pushed, and it is read from the
configuration at the checked commit. While it is `true`:

- the autofix job pushes a parentless commit holding only the exact fix archive to the hidden ref
  `refs/cropshare/audit/pr-<N>/<original head sha>` in the base repository, never to a branch;
- the fix workflow's `notice` job then comments on the pull request with the heads before and
  after, the number of rewritten commits, links to the recorded archive, how long the record is
  kept, how to reset a local checkout, and a reminder that the rewrite does not erase data from
  GitHub.

With `false`, no record is made, so there is nothing to comment on, and the rewrite is pushed as
usual. Either step failing only logs a warning. See
[History rewrite](history-rewrite.md#in-the-autofix-job-trusted) for the details and
[Inspecting a rewrite](history-rewrite.md#inspecting-a-rewrite) for retrieving the archive.

Like `history_rewrite`, this key is not part of pre-commit.ci's schema, and Cropshare validates it
itself.

### `history_rewrite_record_days`

A whole number of days, `0` or more, default `30`. Booleans, negative numbers, fractions and
strings are a validation error. The fix workflow's `prune` job, which runs on the template's weekly
schedule and on `workflow_dispatch`, reads it from the configuration on the default branch and
deletes the history rewrite records of pull requests that have been closed or merged for at least
that many days. Records of pull requests that no longer exist are deleted too, and records of open
pull requests are always kept. With `0`, a record is deleted by the first prune run after its pull
request closes.

If the default branch's configuration is missing or invalid, the job uses 30 days (with a warning
for an invalid file). GitHub may keep the deleted objects for a while after the ref is removed. See
[History rewrite](history-rewrite.md#what-the-record-exposes).

This key is not part of pre-commit.ci's schema; Cropshare validates it itself.

### `changed_files_only`

`true` or `false`, default `false`. It applies to every hook. With the default, the hooks job runs
`pre-commit run --all-files`, as pre-commit.ci does. With `true`, it runs
`pre-commit run --from-ref <merge base> --to-ref <head>` instead, so only files changed since the
merge base are checked and fixed:

| Run | Compared with |
| --- | --- |
| Pull request | The merge base of the pull request's base commit and its head, also in the fix workflow's re-runs |
| Push | The merge base of the commit before the push (`github.event.before`) and the pushed commit |
| No usable base: an empty or all-zero sha, as for a new branch or a `workflow_dispatch` run | Nothing: all files are checked, with the notice "changed_files_only: no base commit to compare with, checking all files" |
| No merge base found after deepening the clone | Nothing: all files are checked, with the warning "changed_files_only: ...; checking all files" |

The job notes which commit it compared with ("changed_files_only: checking files changed since
<sha12>"). The second hook run, after fixes, uses the same files.

The trade-off: problems that are already on the default branch are not reported or fixed until a
pull request changes the file that has them. Run `pre-commit run --all-files` once, locally, to
clean the repository before turning this on.

With [`history_rewrite`](#history_rewrite), this also stops the check from fixing dirty files that
the pull request does not touch; see
[History rewrite](history-rewrite.md#choosing-which-notebooks).

Like `history_rewrite`, this key is not part of pre-commit.ci's schema, and Cropshare validates it
itself.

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
  autoupdate: false
  skip: [mypy]
  submodules: true
  history_rewrite: ['*.ipynb']
  history_rewrite_notice: false
  history_rewrite_record_days: 7
  changed_files_only: true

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
| Hooks job (`cropshare run`) | The checked-out commit: the pull request head, or the pushed commit | `skip`, `submodules`, `history_rewrite`, `changed_files_only` |
| Autofix job (`cropshare autofix`, also after a `cropshare autofix` comment) | The checked commit, read through the API, never from the handed-over fix | `autofix_prs`, `autofix_commit_msg`, `history_rewrite`, `history_rewrite_notice` |
| Autoupdate job (`cropshare autoupdate`) | The default branch, then `autoupdate_branch` if set | `autoupdate`, `autoupdate_branch`, `autoupdate_schedule`, `autoupdate_commit_msg` |
| Notice and prune jobs (`cropshare notice`, `cropshare prune`) | The default branch, read through the API | `history_rewrite_record_days` |

## Validation

Validation uses pre-commit.ci's schema (the `pre-commit-ci-config` package), then Cropshare's own
checks for `history_rewrite`, `history_rewrite_notice`, `history_rewrite_record_days`,
`changed_files_only`, `autoupdate` and the update branch name. Besides the `ci:` keys, the schema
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
| Bad `history_rewrite_notice` | `.pre-commit-config.yaml: ci.history_rewrite_notice must be true or false` |
| Bad `history_rewrite_record_days` | `.pre-commit-config.yaml: ci.history_rewrite_record_days must be a whole number of days, 0 or more` |
| Bad `changed_files_only` | `.pre-commit-config.yaml: ci.changed_files_only must be true or false` |
| Bad `autoupdate` | `.pre-commit-config.yaml: ci.autoupdate must be true or false` |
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
