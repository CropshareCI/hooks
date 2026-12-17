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

There are two ways to install Cropshare hooks. This step and the next describe the default, two
workflow files (option A). To keep everything in one file instead, follow
[Option B: one file](#option-b-one-file) in place of steps 2 and 3. Install one or the other, never
both.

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

## Option B: one file

From 2.2.0, [`templates/cropshare-single.yml`](../templates/cropshare-single.yml) replaces both
templates with one workflow file. Use it in place of steps 2 and 3; steps 1 and 4 to 7 apply as
written.

**Prerequisites.** The single file uses `pull_request_target` for fork pull requests.

- **Private and internal repositories:** nothing to do; it works as installed. The
  [private variant](#private-or-internal-repository) below is simpler still, with one run per pull
  request event.
- **Public repositories:** GitHub blocks `pull_request_target` on public repositories by default
  ([GitHub's default policy](https://gh.io/securely-using-pull_request_target#default-policy-for-pull_request_target)).
  Before installing, a repository administrator or organisation owner must add an Actions policy
  that allows it: Settings, Actions, Policies, New policy, enforcement **Active**, **Restrict
  events**. Restrict events is an allowlist, so list every event the workflow uses:
  `pull_request`, `pull_request_target`, `push`, `issue_comment`, `schedule` and
  `workflow_dispatch` (and `workflow_run` if the policy also covers repositories that use the
  two-file setup). See GitHub's [control workflow execution](https://docs.github.com/en/actions/how-tos/administer/control-workflow-execution) guide.
  Without the policy, every pull request event produces a `pull_request_target` run that fails
  with `startup_failure`, and fork pull requests get no check, no status and no fix.
- **Public repositories without that policy:** use the two-file setup (option A). It handles forks
  through `workflow_run`, which the default policy does not affect, and posts their statuses.
  Dropping `pull_request_target` from the single file is not a substitute: a fork's
  `pull_request` run has a read-only token and cannot post `cropshare/pre-commit`, so branch
  protection would block fork pull requests.

```bash
mkdir -p .github/workflows
curl -fsSL -o .github/workflows/cropshare.yml \
  https://raw.githubusercontent.com/cropshareci/hooks/v2/templates/cropshare-single.yml
```

If you already have the two-file setup, this overwrites its `cropshare.yml`; also delete
`.github/workflows/cropshare-fix.yml`. With both setups installed, both act on the same pull
requests.

| Job | Runs on | Does |
| --- | --- | --- |
| `check` | `pull_request` from the same repository, `push` to `main` or `master`, Run workflow with task `check` | Runs the hooks read-only, then posts `cropshare/pre-commit` and pushes fixes, as in the two-file setup. |
| `fork` | `pull_request_target` from a fork | The same for fork pull requests, in one run: hooks read-only without secrets or cache, the fix pushed to the fork with the push token. |
| `notice` | after `check` or `fork` failed | Comments on the pull request about a [history rewrite](history-rewrite.md). |
| `fix` | `issue_comment`, the weekly `schedule`, Run workflow with task `autoupdate` or `autofix` | Comment commands, autoupdate, expiry of history rewrite records, and (task `autofix` with a `pull-request` number) a manual autofix. |

What is different from the two-file setup:

- Every pull request event starts two runs, one for `pull_request` and one for
  `pull_request_target`; the one that does not apply finishes at once with its jobs skipped.
- Fork pull requests are checked and fixed in one run, without waiting for the fork's own check and
  a `workflow_run`. The `fork` job runs on `pull_request_target`, which security scanners flag;
  [Tokens and security](tokens-and-security.md#pull_request_target-in-the-single-file-template)
  explains why it is safe here.
- The `fork` job runs with your configuration variables, so fork code goes to your runners if the
  runner variables point there (see [Runners](runners.md#with-the-single-file-template)).
- The repository or organisation variable `CROPSHARE_FORK_AUTOFIX` set to `false` stops fixes being
  pushed to fork pull requests. They are still checked, read-only, and get the
  `cropshare/pre-commit` status. To keep fork code out of `pull_request_target` runs entirely, use
  the two-file setup with `fork-autofix: false`.
- Nothing depends on the workflow's name, so you can rename it.
- In the checks list the jobs appear as `check / pre-commit`, `check / autofix`, and so on. The
  status to require is still `cropshare/pre-commit`.
- To run autoupdate by hand: Actions, cropshare, Run workflow, task `autoupdate`.

As with the fix workflow, `pull_request_target`, `issue_comment` and `schedule` runs use the copy
on the default branch, so fork fixes, comment commands and autoupdate start working once the file
is merged. [examples/notebooks-single-file](../examples/notebooks-single-file/README.md) is a
complete example, and [Workflows](workflows.md#cropshare-singleyml-one-file) has every detail.

### Private or internal repository

From the release after v2.2.0, a private or internal repository can use
[`templates/cropshare-single-private.yml`](../templates/cropshare-single-private.yml) instead. It is
the single file without `pull_request_target` and without the `fork` job. Until that release the
file is only on `main`; afterwards, `v2` in the URL works too:

```bash
mkdir -p .github/workflows
curl -fsSL -o .github/workflows/cropshare.yml \
  https://raw.githubusercontent.com/cropshareci/hooks/main/templates/cropshare-single-private.yml
```

- Every pull request event starts one run, not two.
- The `check` job takes every pull request, including any from forks; the `notice` job follows a
  failed `check`; the `fix` job is unchanged.
- No Actions policy is needed, because `pull_request_target` is not used.
- Fork pull requests are rare in private repositories (the organisation must allow forking private
  repositories). They are checked; their `cropshare/pre-commit` status is posted only when the
  repository setting "Send write tokens to workflows from fork pull requests" is on, and fixes are
  not pushed to forks automatically (a `cropshare autofix` comment still can, with a push token).

If the repository ever becomes public or starts taking fork pull requests, switch to
`cropshare-single.yml` or the two files.
[examples/drop-in-private](../examples/drop-in-private/README.md) is the same workflow with its
settings written in, needing no variables.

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
default branch (see [Tokens and security](tokens-and-security.md#required-check)). With the single
file, it comes from the `fork` job, so the file must be on the default branch.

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

### Running things by hand

| To | Two files | Single file |
| --- | --- | --- |
| Check a branch | Actions, cropshare, Run workflow | Actions, cropshare, Run workflow, task `check` |
| Update hook revisions now | Actions, cropshare fix, Run workflow, `pull-request` left at `0` | task `autoupdate` |
| Check and fix a pull request now, as `cropshare autofix` does | Actions, cropshare fix, Run workflow, `pull-request` set to its number | task `autofix`, `pull-request` set to its number |

The last row is available from the release after v2.2.0; see
[Comment commands](comment-commands.md#starting-an-autofix-by-hand).

## Pinning a version

The templates reference `@v2`, a tag that moves to each new 2.x release. Release commits point the
workflows' internal references (the setup action and, in `fix.yml`, `check.yml`) at their own
release tag, so one reference pins the workflows and the Python code together:

| Reference | You get |
| --- | --- |
| `@v2` | Fixes and features from every 2.x release, with no action on your side. |
| `@v2.0.0` | Exactly 2.0.0. Releases are immutable, so the tag never moves. |
| `@<release commit SHA>` | The same as the release tag, pinned by commit. Dependabot can keep it current. |

To pin, change the `uses:` line in both files (every `uses:` line of the single file), for example:

```yaml
    uses: cropshareci/hooks/.github/workflows/check.yml@v2.0.0
```

```yaml
    uses: cropshareci/hooks/.github/workflows/fix.yml@v2.0.0
```

See [Workflows](workflows.md#versioning) for trying unreleased code.

## Next steps

- Using notebooks? [examples/notebooks](../examples/notebooks/README.md) is a ready-to-copy setup
  ([examples/notebooks-single-file](../examples/notebooks-single-file/README.md) with one file),
  and [History rewrite](history-rewrite.md) explains how it keeps outputs out of every commit.
- Coming from pre-commit.ci? Read [Migrating from pre-commit.ci](migrating-from-pre-commit-ci.md).
- Add the badge: see [Migrating from pre-commit.ci](migrating-from-pre-commit-ci.md#badge).
