# Migrating from pre-commit.ci

Cropshare hooks reads the same `.pre-commit-config.yaml` as pre-commit.ci, so most repositories
switch over by adding two workflow files and removing the pre-commit.ci app. This page lists what
stays the same, what is different, and the steps. Upgrading an existing Cropshare hooks v1 setup is
covered [at the end](#upgrading-from-cropshare-hooks-v1).

## What stays the same

- **The configuration file.** Your `repos:` and `ci:` sections need no changes.
- **The `ci:` keys.** `autofix_commit_msg`, `autofix_prs`, `autoupdate_branch`,
  `autoupdate_commit_msg`, `autoupdate_schedule`, `skip` and `submodules` keep their meaning. The
  file is validated with pre-commit.ci's own schema, the MIT-licensed
  [pre-commit-ci-config](https://github.com/pre-commit-ci/pre-commit-ci-config) package, so a file
  that pre-commit.ci accepts is accepted here and errors read the same. Cropshare adds four keys,
  `history_rewrite`, `history_rewrite_notice`, `history_rewrite_record_days` and
  `changed_files_only` (and `autoupdate` from the release after v2.2.0), and one rule: `autoupdate_branch` cannot be `cropshare-update-config`. See [Configuration](configuration.md).
- **The default image.** The hooks job runs in `ghcr.io/pre-commit-ci/runner-image:latest-full`,
  pre-commit.ci's MIT-licensed runner image, so hook languages that work there work here.
- **The behaviour.** Hooks run on every pull request and on pushes, fixes are committed to the pull
  request, and autoupdate opens a pull request on the configured schedule.

## What is different

| Topic | pre-commit.ci | Cropshare hooks |
| --- | --- | --- |
| Where it runs | pre-commit.ci's servers | GitHub Actions in your repository, on `ubuntu-latest` or your own runners |
| Setup | Install the GitHub App | Copy two workflow files, or one; see [Getting started](getting-started.md) |
| Default autofix commit message | `[pre-commit.ci] auto fixes from pre-commit.com hooks` | `[cropshare] auto fixes from pre-commit hooks` |
| Default autoupdate commit message | `[pre-commit.ci] pre-commit autoupdate` | `[cropshare] pre-commit autoupdate` |
| Autoupdate branch | `pre-commit-ci-update-config` | `cropshare-update-config` |
| Comment commands | `pre-commit.ci autofix`, `pre-commit.ci run` | `cropshare autofix`, `cropshare run` ([Comment commands](comment-commands.md)) |
| Logs | results.pre-commit.ci | The Actions run, with a step summary of the hook output |
| Badge | results.pre-commit.ci badge | GitHub workflow badge (below) |
| Required check | pre-commit.ci's status | The commit status `cropshare/pre-commit` |
| Turning scheduled autoupdate off | Not possible | `autoupdate: false` in `ci:`, from the release after v2.2.0; manual runs still update ([Autoupdate](autoupdate.md#turning-autoupdate-off)) |
| Hook network access | Never | Allowed by default; opt in to a network-less Docker sandbox ([Runners](runners.md#docker-sandbox)) |
| Hook environment cache | Shared across all users | Per repository, in the Actions cache, so first runs are slower |
| Fork pull requests | Fixes pushed by the app | Pushed by the fix workflow with a GitHub App or token; the fork must allow edits from maintainers ([Tokens and security](tokens-and-security.md#fork-pull-requests)) |
| History rewrite | Not available | `history_rewrite` cleans files in every pull request commit ([History rewrite](history-rewrite.md)) |
| Files checked | Always all files (`--all-files`) | All files by default; `changed_files_only: true` checks only files changed since the merge base ([Configuration](configuration.md#changed_files_only)) |
| Price | Free for public repositories, paid for private ones | Free for both; you pay for any Actions minutes or runners used |

The default commit messages only change if your configuration does not set them. If you set
`autofix_commit_msg` or `autoupdate_commit_msg` explicitly, your text is used as before.

Your existing `skip:` list keeps working. Hooks that you skipped on pre-commit.ci because they need
the network will run here if you remove them from `skip`, unless you enable the Docker sandbox.

## Steps

1. Follow [Getting started](getting-started.md) to add `cropshare.yml` and `cropshare-fix.yml` and
   get them onto the default branch, or the single file `cropshare-single.yml` instead
   ([Option B: one file](getting-started.md#option-b-one-file)), or for a private or internal
   repository `cropshare-single-private.yml`.
2. Uninstall pre-commit.ci, so two services do not push fixes to the same pull requests:
   - for an organisation: organisation **Settings, GitHub Apps**, then **Configure** next to
     pre-commit ci, and either remove the repository from the app's repository list or uninstall
     the app;
   - for a personal account: **Settings, Applications, Installed GitHub Apps**, then the same.
3. Close any open pull request from the `pre-commit-ci-update-config` branch and delete the branch.
   Cropshare opens its own from `cropshare-update-config`.
4. In branch protection or rulesets, replace the pre-commit.ci status with `cropshare/pre-commit`.
   See [Getting started](getting-started.md#7-require-the-status-in-branch-protection).
5. Replace the badge in your README.
6. Optional: if your `ci:` section sets `autofix_commit_msg` or `autoupdate_commit_msg` to
   pre-commit.ci's wording, change or remove them.

## Badge

Replace the results.pre-commit.ci badge with the workflow badge of your check workflow. Substitute
`OWNER`, `REPO`, the file name of your check workflow and your default branch:

```markdown
[![cropshare](https://github.com/OWNER/REPO/actions/workflows/cropshare.yml/badge.svg?branch=main)](https://github.com/OWNER/REPO/actions/workflows/cropshare.yml?query=branch%3Amain)
```

The badge shows the result of the latest `cropshare` run on that branch.

## Upgrading from Cropshare hooks v1

Version 2.0.0 is a breaking release. In v1 the check job uploaded the fix as an artifact and a
`workflow_run` job in the fix workflow pushed it. In v2 the fix is handed between two jobs of the
check run as a job output, and same-repository pull requests are fixed inside the check run. No
artifacts are used.

Replace both workflow files with the v2 templates (step 2 of
[Getting started](getting-started.md#2-copy-the-two-templates)), then re-apply your own edits. The
v1 templates do not work with the v2 workflows: the v1 `cropshare.yml` grants only
`contents: read`, and a called workflow cannot ask for more than its caller grants, so the run
fails to start.

| What changed | v1 | v2 |
| --- | --- | --- |
| Check template permissions | `contents: read` | `contents: write`, `statuses: write`, `pull-requests: read` |
| Check template secrets | none | `push-token`, `app-client-id`, `app-private-key` (from `CROPSHARE_PUSH_TOKEN`, `CROPSHARE_APP_CLIENT_ID`, `CROPSHARE_APP_PRIVATE_KEY`) |
| Who pushes same-repository fixes | `autofix` job of the fix workflow, after `workflow_run` | `autofix` job of the check run |
| Who posts `cropshare/pre-commit` | the fix workflow | the `autofix` job of the check run |
| Fork pull requests | fixed by the `workflow_run` job | the fix workflow re-runs the check with write access when a fork check fails |
| Hand-over between jobs | artifact `cropshare-autofix`, kept 7 days | job outputs, at most 900,000 bytes encoded |
| `retrigger` | input of `fix.yml` | input of `check.yml` (and of `fix.yml`, for `cropshare autofix` comments) |
| `workflow` input of `fix.yml` | file name of the check workflow, default `cropshare.yml` | optional; empty finds the check run by the reusable workflow it calls |
| Pinning the Python code | needed `cropshare-version` set to the same ref | `@v2.0.0` or the release commit SHA pins everything |
| Template references | `@v1` | `@v2` |

If you set `retrigger: always` in your v1 `cropshare-fix.yml`, set it in `cropshare.yml` now too.
A `workflow:` line in `cropshare-fix.yml` can usually be removed. If you renamed the check
workflow's `name:`, keep the `workflows:` line of `cropshare-fix.yml` matching it.

Branch protection needs no change: the required status is still `cropshare/pre-commit`.
