# Cropshare hooks

Cropshare hooks runs your [pre-commit](https://pre-commit.com) hooks on every pull request and
push, pushes the fixes back to the pull request, and keeps hook revisions up to date, the way
[pre-commit.ci](https://pre-commit.ci) does. It is free and open source (MIT): everything
runs as GitHub Actions workflows, on GitHub-hosted runners by default or on **your own runners**,
selected by label or runner group.

- Same `.pre-commit-config.yaml`, same `ci:` keys, validated with the same schema as pre-commit.ci.
- Autofix commits on pull requests, `cropshare autofix` / `cropshare run` comment commands, scheduled
  autoupdate pull requests.
- Optional network-isolated hook runs in a Docker sandbox.
- A Cropshare extension, `history_rewrite`, that cleans files such as notebooks in every commit of
  a pull request instead of adding a fix commit on top.

GitHub is the primary target. Support for the Cropshare dci engine is planned (see
[Cropshare dci](#cropshare-dci)).

## Quick start

1. Copy [`templates/cropshare.yml`](templates/cropshare.yml) and
   [`templates/cropshare-fix.yml`](templates/cropshare-fix.yml) into `.github/workflows/` of your
   repository. If you rename the check workflow (`name: cropshare`), change the `workflows:` line of
   `cropshare-fix.yml` to the new name. Both files must be on the default branch: GitHub only starts
   `workflow_run`, `issue_comment` and `schedule` workflows from the default branch.
2. Optional: choose where the workflows run by setting the Actions variable `CROPSHARE_RUNS_ON`
   on the repository or organisation (Settings, Secrets and variables, Actions, Variables). The
   value is JSON, for example `["self-hosted","linux"]` or `{"group":"cropshare"}`. Without it, the
   workflows run on GitHub-hosted `ubuntu-latest`. See [Runner targeting](#runner-targeting).
3. On your own runners, make sure they can run Linux containers (the check job runs in
   `ghcr.io/pre-commit-ci/runner-image:latest-full` by default) and have `python3` and `git` on the
   host (the fix jobs run on the host). GitHub-hosted runners already do.
4. Optional: add a GitHub App or a personal access token so fixes can be pushed to fork pull
   requests and so pushes start CI again. See [Tokens and retriggering](#tokens-and-retriggering).
5. In branch protection or a ruleset, require the status **`cropshare/pre-commit`**.

Add a `ci:` section to `.pre-commit-config.yaml` if you need anything other than the defaults
([examples/basic](examples/basic/.pre-commit-config.yaml) lists every key with its default).

### Customising the templates

The reusable workflows take these inputs; add them under `with:` in your copy of a template.

`check.yml` (called from `cropshare.yml`):

| Input | Default | Meaning |
| --- | --- | --- |
| `runs-on` | `'"ubuntu-latest"'` | Runner selection as JSON. |
| `image` | `ghcr.io/pre-commit-ci/runner-image:latest-full` | Container the job runs in. `''` runs on the runner host. |
| `sandbox` | `none` | `docker` runs the hooks in a container without network access. |
| `sandbox-image` | `ghcr.io/pre-commit-ci/runner-image:latest-full` | Image for the Docker sandbox. |
| `install-timeout` | `900` | Seconds allowed for `pre-commit install-hooks`. |
| `run-timeout` | `900` | Seconds allowed for `pre-commit run`. |
| `cropshare-version` | `''` | Git ref of `cropshareci/hooks` whose Python package runs. Empty uses the copy shipped with the workflow version you reference. |

`fix.yml` (called from `cropshare-fix.yml`):

| Input | Default | Meaning |
| --- | --- | --- |
| `fix-runs-on` | `'"ubuntu-latest"'` | Runner selection for the trusted jobs, as JSON. |
| `workflow` | `''` | Optional file name of your check workflow; empty finds the check run by commit. |
| `retrigger` | `never` | `never` or `always`; see [Tokens and retriggering](#tokens-and-retriggering). |
| `autoupdate-sandbox` | `none` | `docker` runs `pre-commit autoupdate` in a container. |
| `image` | `ghcr.io/pre-commit-ci/runner-image:latest-full` | Image for the autoupdate sandbox. |
| `cropshare-version` | `''` | As for `check.yml`. |

To try an unreleased change, reference the workflows at a branch and set `cropshare-version` to the
same branch, for example `uses: cropshareci/hooks/.github/workflows/check.yml@main` with
`cropshare-version: main`.

Secrets of `fix.yml`, all optional: `push-token`, `app-client-id`, `app-private-key`. The template maps
them from the repository or organisation secrets `CROPSHARE_PUSH_TOKEN`, `CROPSHARE_APP_CLIENT_ID` and
`CROPSHARE_APP_PRIVATE_KEY`.

## Feature parity with pre-commit.ci

| pre-commit.ci feature | Cropshare hooks | Notes |
| --- | --- | --- |
| Run hooks on pull requests and pushes | Yes | Runs on your runners. Logs are in the Actions run, with a step summary. There is no separate results website. |
| Autofix commits on pull requests | Yes | Fixes are computed by the read-only check job and pushed by a separate trusted job. Fork pull requests need a GitHub App or PAT, and the fork must allow edits from maintainers. |
| `pre-commit.ci autofix` comment | Yes, as `cropshare autofix` | Applies the latest fix for the pull request head even when `autofix_prs: false`. |
| `pre-commit.ci run` comment / re-run | Yes, as `cropshare run` | Re-runs the latest check run for the head commit. The Actions "Re-run jobs" button also works. |
| Autoupdate pull requests | Yes | Weekly cron in the template; `monthly` and `quarterly` run on the first scheduled run in the first 7 days of the month (quarter). The branch is `cropshare-update-config` instead of `pre-commit-ci-update-config`. Running the workflow manually forces an update. |
| `autoupdate_branch`, `autoupdate_commit_msg`, `autofix_commit_msg` | Yes | Default messages say `[cropshare]` instead of `[pre-commit.ci]`. |
| `skip` | Yes | Passed to pre-commit as `SKIP`. |
| `submodules` | Yes | `git submodule update --init --recursive` before running. |
| Hook environment caching | Yes, per repository | `actions/cache`, keyed by runner OS and architecture, image, sandbox and the config file hash, with prefix fallback. pre-commit.ci shares warm environments across all its users, so first runs here are slower. |
| Hooks run without network access | Opt-in | `sandbox: docker` with `image: ''`. Without it, hooks have network access, as with plain GitHub Actions. |
| Badge | Yes | GitHub workflow badge rather than a results.pre-commit.ci badge. |
| Configuration validation | Yes | Same upstream schema (`pre-commit-ci-config`), plus the Cropshare `history_rewrite` key. |
| Free for public repositories, paid for private ones | Free for both | You pay for, and maintain, the runners. |
| History rewrite for selected files | Cropshare only | See below. |

## History rewrite

Some fixes belong in every commit rather than in a commit on top. The usual case is notebook
outputs: once a notebook with outputs is in a commit, the outputs stay in the repository's history
even if a later commit strips them. With `history_rewrite`, Cropshare rewrites the pull request's
commits so each of them already contains the cleaned files.

```yaml
ci:
  history_rewrite: ['*.ipynb']

repos:
  - repo: https://github.com/kynan/nbstripout
    rev: 0.9.2
    hooks:
      - id: nbstripout
```

The full file is in [examples/notebooks](examples/notebooks/.pre-commit-config.yaml). Patterns are
shell globs matched against the full path and against the file name, so `*.ipynb` matches notebooks
in any directory.

How it works:

1. In the check job, when the hooks change a file matching `history_rewrite` on a pull request,
   Cropshare deepens the shallow checkout to the merge base and replays the pull request's commits
   one by one. For each commit it runs the hooks only on the matching files that differ from the
   merge base and records a new commit with the same tree apart from those files, and the same
   author, committer, dates and message. The rewritten commits travel in the artifact as a git
   bundle, together with a patch for any fixes outside the rewritten files.
2. The trusted fix job treats the bundle as untrusted input and verifies it before pushing: the old
   head must equal the commit the check ran on, both histories must have the same number of
   commits, each commit pair must have identical author and committer identities, dates and
   messages, every path changed by the rewrite must match `history_rewrite` in the configuration at
   the head commit, and the final tree must equal the original head with the plain fix patch
   applied. Only then does it push, with `--force-with-lease` against the old head.
3. Anything that does not fit (merge commits in the pull request, more than 250 commits, a hook
   that fails on an older commit) falls back to a normal autofix commit, with a warning.

Rewriting changes commit hashes on the pull request branch, so contributors need to reset their
local branch (`git fetch && git reset --hard @{u}`) before pushing again. Pushes to the default
branch are never rewritten.

## Comment commands

On a pull request, comment with one of these as the first line:

- `cropshare autofix`: push the fix from the latest check run for the head commit.
- `cropshare run`: re-run the latest check run for the head commit.

Commands are accepted from the repository owner, organisation members, collaborators and the
author of the pull request, and acknowledged with a reaction.

## Tokens and retriggering

GitHub does not run workflows for pushes made with the workflow's `GITHUB_TOKEN`. It still records
a `pull_request` run for such a push, but holds it as "action required" (awaiting approval) instead
of running it, so the pull request shows a workflow awaiting approval. Leave it unapproved: the
`cropshare/pre-commit` status already covers the fix commit. This decides how an autofix push is
checked.

- `retrigger: never` (default): fixes to same-repository pull requests are pushed with
  `GITHUB_TOKEN`, so no second CI run starts. Cropshare posts the `cropshare/pre-commit` status on
  the new commit itself: `success` when the check job found the hooks clean after applying the fix,
  `failure` otherwise.
- `retrigger: always`: fixes are pushed with the push token when one is configured, so the full
  check workflow runs again on the fix commit.

Fork pull requests always need a push token, because `GITHUB_TOKEN` cannot write to forks. Such a
push starts CI.

Push token options, in order of preference:

1. **GitHub App.** Create an app with Contents: read and write, Pull requests: read and write and
   Workflows: read and write (needed if a fix touches files under `.github/workflows`), install it
   on the repositories, and store its client ID and private key as the secrets `CROPSHARE_APP_CLIENT_ID` and
   `CROPSHARE_APP_PRIVATE_KEY`. Commits are authored as `<app-slug>[bot]`.
2. **Personal access token** stored as `CROPSHARE_PUSH_TOKEN`. A fine-grained token with Contents
   and Pull requests read and write on the repositories works. Commits are authored as
   `github-actions[bot]`.

Use the commit status `cropshare/pre-commit` as the required check, not the
`cropshare / pre-commit` job: with `retrigger: never` the fix commit has no job run, only the status.
The fix workflow posts the status for every completed check run, including pushes to the default
branch.

Autoupdate pull requests opened with a push token get normal CI runs. Without one they are opened
with `GITHUB_TOKEN` and get no run; start one with `workflow_dispatch` of your check workflow on the
`cropshare-update-config` branch, or close and reopen the pull request. Opening them with
`GITHUB_TOKEN` also needs "Allow GitHub Actions to create and approve pull requests" enabled for the
organisation and the repository.

## Runner targeting

Every reusable workflow takes its runner selection as a JSON string and uses it as
`runs-on: ${{ fromJSON(inputs.runs-on) }}`, so all forms of `runs-on` work:

| `CROPSHARE_RUNS_ON` value | Selects |
| --- | --- |
| `"self-hosted"` | any runner with that label |
| `["self-hosted","linux","x64"]` | runners with all of these labels |
| `{"group":"cropshare"}` | any runner in the runner group |
| `{"group":"cropshare","labels":["linux"]}` | runners in the group with these labels |
| `"ubuntu-latest"` | a GitHub-hosted runner (the default) |

The templates read `vars.CROPSHARE_RUNS_ON` for the check job and
`vars.CROPSHARE_FIX_RUNS_ON`, falling back to `vars.CROPSHARE_RUNS_ON`, for the trusted fix jobs.
Set them once as organisation variables to point every repository at a runner group. A repository
variable with the same name overrides the organisation one. Runner groups must allow the
repository, and public repositories need the group's "Allow public repositories" setting.

GitHub does not pass configuration variables to workflows triggered by pull requests from forks, so
fork pull requests always run the check on the template's fallback, `"ubuntu-latest"`. To send fork
pull requests to your own runners too, replace the fallback in your copy of `cropshare.yml`, for
example `runs-on: ${{ vars.CROPSHARE_RUNS_ON || '{"group":"cropshare-forks"}' }}`. Use ephemeral
runners for that group, since fork pull requests run code from outside your organisation.

### Container or host

The check job runs in the image given by `image`. Passing an empty string runs it directly on the
runner host. This is written as

```yaml
container: ${{ inputs.image }}
```

When a job's `container` evaluates to an empty string, the GitHub Actions runner treats the job as
having no container (the runner's template converter returns no container for an empty string or
an empty `image`; this was added so matrix jobs can switch containers off). This is the simplest
form that actionlint accepts, it needs no `fromJSON` construction of a container object, and
`${{ inputs.image || null }}` adds nothing because an empty string already means "no container".

On the host, the check job needs `python3` (with `venv` or `virtualenv`), `git` and whatever
toolchains your hooks use. The Docker sandbox needs Docker on the host, so use it with `image: ''`:

```yaml
jobs:
  cropshare:
    uses: cropshareci/hooks/.github/workflows/check.yml@v1
    with:
      runs-on: ${{ vars.CROPSHARE_RUNS_ON || '"ubuntu-latest"' }}
      image: ''
      sandbox: docker
```

In the sandbox, hook environments are installed with network access in a scratch directory that
contains only the configuration, then the hooks run with `--network none`, all capabilities
dropped, `no-new-privileges`, your user id and the hook cache mounted read-only.

When the check job runs in a container as root on a persistent self-hosted runner, its last step
hands the workspace back to the runner's user so later jobs can clean it.

## Security model

- **Check job (untrusted).** Runs the hooks, which are code chosen by the pull request. It has
  `contents: read` only, receives no secrets, and its only output is the `cropshare-autofix`
  artifact (kept 7 days).
- **Fix jobs (trusted).** Triggered by `workflow_run`, `issue_comment`, `schedule` and
  `workflow_dispatch`, so they run the workflow from your default branch with write permissions
  and secrets. They never check out or execute pull request code. The autofix job downloads the
  artifact, validates its paths and size, checks that the pull request is open and its head is
  still the commit that was checked, and applies the patch with git. Every job has its own minimal
  `permissions` block. Concurrency groups per pull request (per head branch for fork pull
  requests, whose number `workflow_run` does not report) and one for autoupdate queue jobs that
  would push to the same branch, and every push is guarded by the expected head commit.
- **Autoupdate** runs `pre-commit autoupdate`, which clones hook repositories but runs none of
  their code. `autoupdate-sandbox: docker` isolates it further.
- **Self-hosted runners and forks.** A pull request from a fork runs its hooks on your runner.
  Use ephemeral runners (one job per runner, fresh each time) or `sandbox: docker` for repositories
  that accept outside contributions, require approval for workflows from outside contributors,
  and keep the trusted fix jobs on a separate runner group through `CROPSHARE_FIX_RUNS_ON`.
  Caches written by pull request runs are scoped to that pull request by GitHub, so a pull request
  cannot poison the default branch's hook cache.

## Badge

The workflow badge of your check workflow:

```markdown
[![cropshare](https://github.com/OWNER/REPO/actions/workflows/cropshare.yml/badge.svg?branch=main)](https://github.com/OWNER/REPO/actions/workflows/cropshare.yml?query=branch%3Amain)
```

## Configuration reference

All keys go under `ci:` in `.pre-commit-config.yaml` and are optional.

| Key | Default | Meaning |
| --- | --- | --- |
| `autofix_commit_msg` | `[cropshare] auto fixes from pre-commit hooks` followed by a link to this project | Message of autofix commits. |
| `autofix_prs` | `true` | Push fixes to pull requests automatically. When `false`, comment `cropshare autofix` to apply them. |
| `autoupdate_branch` | `''` (default branch) | Branch the autoupdate pull request targets. Cannot be `cropshare-update-config`. |
| `autoupdate_commit_msg` | `[cropshare] pre-commit autoupdate` | Message and pull request title of autoupdate commits. |
| `autoupdate_schedule` | `weekly` | `weekly`, `monthly` or `quarterly`. |
| `skip` | `[]` | Hook ids to skip in CI. Every id must exist in the configuration. |
| `submodules` | `false` | Check out submodules recursively before running. |
| `history_rewrite` | `[]` | Cropshare extension: globs of files whose fixes are rewritten into every pull request commit. |

## Cropshare dci

Running Cropshare hooks on the Cropshare dci engine is planned. `cropshare run` already works from
a plain checkout with no GitHub environment, so a dci-native template can call it directly. The
rest waits on dci features that are missing today:

- no event payload and no `GITHUB_*` identity variables;
- no `workflow_run` or `issue_comment` triggers;
- `runs-on` expressions are not evaluated;
- the scalar form of `container:` is not supported;
- `GITHUB_ACTION_PATH` is not set in composite actions;
- artifacts are not shared between runs;
- the forge providers are stubs.

## Credits

- Configuration validation uses [pre-commit-ci/pre-commit-ci-config](https://github.com/pre-commit-ci/pre-commit-ci-config) (MIT).
- The default image is [pre-commit-ci/runner-image](https://github.com/pre-commit-ci/runner-image) (MIT).
- Hooks are run by [pre-commit](https://github.com/pre-commit/pre-commit) (MIT).

Cropshare hooks is an independent project. It is not affiliated with or endorsed by pre-commit.ci
or the pre-commit project.

## License

MIT, see [LICENSE](LICENSE).

The "Cropshare" name and marks belong to their owner. The MIT license covers the code only and
grants no rights to use these names or marks.
