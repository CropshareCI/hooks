# Getting started

This guide sets up Cropshare hooks on one repository. It works the same for a repository in any
organisation or user account: the workflows are called from the public `cropshareci/hooks`
repository and run on GitHub-hosted `ubuntu-latest` unless you choose otherwise.

You need admin access to the repository (and to the organisation for the organisation-level
settings in step 4).

## 1. Add a pre-commit configuration

If the repository has no `.pre-commit-config.yaml` in its root yet, add one. A minimal example:

```yaml
repos:
  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: v6.0.0
    hooks:
      - id: trailing-whitespace
      - id: end-of-file-fixer
      - id: check-yaml
```

A `ci:` section is optional. Without one, every key takes its default. See
[Configuration](configuration.md) for the keys, and
[examples/basic](../examples/basic/.pre-commit-config.yaml) for a file that lists all of them.

## 2. Copy the two templates

Copy [`templates/cropshare.yml`](../templates/cropshare.yml) and
[`templates/cropshare-fix.yml`](../templates/cropshare-fix.yml) into `.github/workflows/`:

```bash
mkdir -p .github/workflows
curl -fsSL -o .github/workflows/cropshare.yml \
  https://raw.githubusercontent.com/cropshareci/hooks/v2/templates/cropshare.yml
curl -fsSL -o .github/workflows/cropshare-fix.yml \
  https://raw.githubusercontent.com/cropshareci/hooks/v2/templates/cropshare-fix.yml
```

| File | Workflow name | Triggers | Does |
| --- | --- | --- | --- |
| `cropshare.yml` | `cropshare` | `pull_request`, `push` to `main` or `master`, `workflow_dispatch` | Runs the hooks in a read-only job, then posts the `cropshare/pre-commit` status and pushes fixes to same-repository pull requests from a separate job. |
| `cropshare-fix.yml` | `cropshare fix` | `workflow_run` of `cropshare`, `issue_comment`, weekly `schedule`, `workflow_dispatch` | Fixes fork pull requests whose check failed, handles comment commands, comments on history rewrites and deletes their expired records, runs autoupdate. |

The check template, as shipped:

```yaml
name: cropshare

on:
  pull_request:
  push:
    branches: [main, master]
  workflow_dispatch:

permissions:
  contents: write
  statuses: write
  pull-requests: read

concurrency:
  group: cropshare-${{ github.event.pull_request.number || github.ref }}
  cancel-in-progress: true

jobs:
  cropshare:
    uses: cropshareci/hooks/.github/workflows/check.yml@v2
    with:
      runs-on: ${{ vars.CROPSHARE_RUNS_ON || '"ubuntu-latest"' }}
      runner-group: ${{ vars.CROPSHARE_RUNNER_GROUP }}
      runner-labels: ${{ vars.CROPSHARE_RUNNER_LABELS }}
      fix-runs-on: ${{ vars.CROPSHARE_FIX_RUNS_ON || vars.CROPSHARE_RUNS_ON || '"ubuntu-latest"' }}
      fix-runner-group: ${{ vars.CROPSHARE_FIX_RUNNER_GROUP || (vars.CROPSHARE_FIX_RUNS_ON == '' && vars.CROPSHARE_RUNNER_GROUP || '') }}
      fix-runner-labels: ${{ vars.CROPSHARE_FIX_RUNNER_LABELS || (vars.CROPSHARE_FIX_RUNS_ON == '' && vars.CROPSHARE_RUNNER_LABELS || '') }}
    secrets:
      push-token: ${{ secrets.CROPSHARE_PUSH_TOKEN }}
      app-client-id: ${{ secrets.CROPSHARE_APP_CLIENT_ID }}
      app-private-key: ${{ secrets.CROPSHARE_APP_PRIVATE_KEY }}
```

Edits you may need:

- If your default branch is not called `main` or `master`, add it to `push: branches:` in
  `cropshare.yml`, otherwise pushes to it are not checked.
- The file names do not matter. The workflow name does in one place: the fix workflow listens for
  completed runs of a workflow named `cropshare` (`workflow_run: workflows: [cropshare]`). If you
  rename the check workflow, change that line to match, or fork pull requests are never fixed.

Every other option is described in [Workflows](workflows.md).

## 3. Get both files onto the default branch

The check workflow runs from the pull request's own copy, so a pull request that adds
`cropshare.yml` is checked, and fixed, straight away. GitHub only starts `workflow_run`,
`issue_comment` and `schedule` workflows from the copy on the default branch, so fixes for fork
pull requests, comment commands and autoupdate start working only after `cropshare-fix.yml` is
merged.

## 4. Check the organisation and repository settings

Both settings are under **Settings, Actions, General**, at organisation level and at repository
level. A repository cannot enable something its organisation has disabled.

**Allowed actions.** If the policy is anything other than "Allow all actions and reusable
workflows", allow:

- actions created by GitHub (the workflows use `actions/checkout`, `actions/cache` and
  `actions/create-github-app-token`, each pinned to a commit SHA);
- `cropshareci/*`, which covers the reusable workflows and the `cropshareci/hooks/actions/setup`
  action they use.

**Allow GitHub Actions to create and approve pull requests** (under "Workflow permissions").
Enable it at both levels if you want autoupdate pull requests and do not configure a push token.
Without it, autoupdate fails when it opens the pull request; see
[Troubleshooting](troubleshooting.md#autoupdate-fails-with-github-actions-is-not-permitted-to-create-or-approve-pull-requests).
The default workflow permissions can stay at "Read repository contents": both templates declare the
permissions they need.

## 5. Optional: choose where the workflows run

Without configuration, every job runs on GitHub-hosted `ubuntu-latest`. To use your own runners,
set Actions variables (Settings, Secrets and variables, Actions, Variables) on the repository or the
organisation:

```bash
gh variable set CROPSHARE_RUNNER_GROUP --org YOUR-ORG --visibility all --body 'cropshare'
gh variable set CROPSHARE_FIX_RUNNER_GROUP --org YOUR-ORG --visibility all --body 'cropshare-trusted'
gh variable set CROPSHARE_RUNS_ON --body '["self-hosted","linux"]'
```

| Variable | Selects runners for |
| --- | --- |
| `CROPSHARE_RUNNER_GROUP`, `CROPSHARE_RUNNER_LABELS` | the hooks job, by runner group (labels optional) |
| `CROPSHARE_RUNS_ON` | the hooks job, as JSON, when no group is set |
| `CROPSHARE_FIX_RUNNER_GROUP`, `CROPSHARE_FIX_RUNNER_LABELS`, `CROPSHARE_FIX_RUNS_ON` | the jobs that push, post statuses and handle comments; they fall back to the hooks job's settings |

Fork pull request runs receive no configuration variables, so their own check runs on the template
fallback, `ubuntu-latest`. Self-hosted runners need to run Linux containers (the hooks job runs in
`ghcr.io/pre-commit-ci/runner-image:latest-full` by default), and need `git` and Python 3.11 or
newer with `venv` or `virtualenv` on the host (the other jobs run on the host).
[Runners](runners.md) covers precedence, forks, host mode and the Docker sandbox.

## 6. Optional: add a push token or GitHub App

Without one, everything works for pull requests from branches in the same repository: fixes are
pushed with the workflow's `GITHUB_TOKEN`, and Cropshare posts the status on the fix commit itself.
Add a token when you need any of these:

- fixes pushed to pull requests from forks (the fork must also allow edits from maintainers);
- CI runs on autoupdate pull requests without starting them by hand;
- a full check run on every fix commit (`retrigger: always`);
- fixes to files under `.github/workflows` (with `retrigger: always`).

Store either a GitHub App's client ID and private key as `CROPSHARE_APP_CLIENT_ID` and
`CROPSHARE_APP_PRIVATE_KEY`, or a personal access token as `CROPSHARE_PUSH_TOKEN`, as repository or
organisation secrets. Both templates already map them. Permissions and trade-offs are in
[Tokens and security](tokens-and-security.md).

## 7. Require the status in branch protection

In branch protection or a ruleset for the default branch, require the status check
**`cropshare/pre-commit`**. GitHub only offers a check for selection after it has been reported, so
do this after the first run.

Require `cropshare/pre-commit`, not the `cropshare / pre-commit` job. When a fix is pushed with
`GITHUB_TOKEN`, no new job runs on the fix commit; only the status is posted there. For fork pull
requests the status comes from the **cropshare fix** workflow, so `cropshare-fix.yml` must be on the
default branch (see [Tokens and security](tokens-and-security.md#required-check)).

## What the first run looks like

Open a pull request from a branch in the repository.

1. The **cropshare** workflow starts the job `cropshare / pre-commit`. It validates
   `.pre-commit-config.yaml`, installs the hook environments and runs
   `pre-commit run --all-files`. The first run installs every environment from scratch and is the
   slowest; later runs restore them from the Actions cache.
2. The job's summary shows "Cropshare hooks: passed", "failed" or "error", the hook output, and a
   "What happens next" section. If hooks modified files, the job fails and hands the fix to the
   next job.
3. The job `cropshare / autofix` starts in the same run. It posts `cropshare/pre-commit` on the
   checked commit. If there is a fix, it commits it as `github-actions[bot]` (or `<app-slug>[bot]`
   with an App) with the message `[cropshare] auto fixes from pre-commit hooks`, pushes it, and
   posts `cropshare/pre-commit` on the new commit: `success` if the hooks passed after the fix,
   `failure` if some still fail.
4. The pull request also shows a **cropshare** run for the fix commit marked "action required".
   That is expected; leave it unapproved (see
   [Troubleshooting](troubleshooting.md#workflow-awaiting-approval-after-an-autofix-push)).

On pushes to the default branch, the autofix job only posts the status; it never pushes there.

The weekly autoupdate runs on Mondays at 06:17 UTC. To try it straight away, run the
**cropshare fix** workflow by hand (Actions, cropshare fix, Run workflow), which forces an update.
See [Autoupdate](autoupdate.md).

## Pinning a version

The templates reference `@v2`, a tag that moves to each new 2.x release. Release commits point the
workflows' internal references (the setup action and, in `fix.yml`, `check.yml`) at their own
release tag, so one reference pins the workflows and the Python code together:

| Reference | You get |
| --- | --- |
| `@v2` | Fixes and features from every 2.x release, with no action on your side. |
| `@v2.0.0` | Exactly 2.0.0. Releases are immutable, so the tag never moves. |
| `@<release commit SHA>` | The same as the release tag, pinned by commit. Dependabot can keep it current. |

To pin, change the `uses:` line in both files, for example:

```yaml
    uses: cropshareci/hooks/.github/workflows/check.yml@v2.0.0
```

```yaml
    uses: cropshareci/hooks/.github/workflows/fix.yml@v2.0.0
```

See [Workflows](workflows.md#versioning) for trying unreleased code.

## Next steps

- Using notebooks? [examples/notebooks](../examples/notebooks/README.md) is a ready-to-copy setup,
  and [History rewrite](history-rewrite.md) explains how it keeps outputs out of every commit.
- Coming from pre-commit.ci? Read [Migrating from pre-commit.ci](migrating-from-pre-commit-ci.md).
- Add the badge: see [Migrating from pre-commit.ci](migrating-from-pre-commit-ci.md#badge).
