# Workflows reference

Cropshare hooks is two reusable workflows in `cropshareci/hooks`, called from two small workflows
that you copy into your repository:

| Your repository | Calls | Jobs |
| --- | --- | --- |
| `.github/workflows/cropshare.yml` (from [`templates/cropshare.yml`](../templates/cropshare.yml)) | [`check.yml`](../.github/workflows/check.yml) | `pre-commit`: runs hook code, read-only, no secrets. `autofix`: posts the status and pushes fixes, never runs repository code. |
| `.github/workflows/cropshare-fix.yml` (from [`templates/cropshare-fix.yml`](../templates/cropshare-fix.yml)) | [`fix.yml`](../.github/workflows/fix.yml) | Fork fixes and `cropshare autofix` comments (both by calling `check.yml` again), `cropshare run` comments, autoupdate. |

Instead of the two files you can install one,
[`templates/cropshare-single.yml`](../templates/cropshare-single.yml), which calls both reusable
workflows; see [`cropshare-single.yml` (one file)](#cropshare-singleyml-one-file). Install one setup
or the other, never both.

For a first installation follow [getting-started.md](getting-started.md). Where the jobs run is
covered in [runners.md](runners.md), tokens and the trust model in
[tokens-and-security.md](tokens-and-security.md), and the commands the jobs call in
[cli.md](cli.md).

## Consumer templates

### `cropshare.yml` (check)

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

| Line | Why |
| --- | --- |
| `name: cropshare` | The fix workflow listens with `workflow_run: workflows: [cropshare]`, which matches the workflow **name**, not the file name. Only fork fixes depend on it. If you rename it, change `workflows:` in `cropshare-fix.yml` to match. |
| `pull_request:` | Every pull request event of the default types (opened, synchronize, reopened). The jobs check the pull request head commit, not the merge commit. |
| `push: branches: [main, master]` | Checks pushes to the default branch so it gets a `cropshare/pre-commit` status too. List your default branch here if it has another name. Pull request branches are not listed, so a push to one does not start a second run next to the `pull_request` run. |
| `workflow_dispatch:` | Lets you start a check by hand on any branch, for example on `cropshare-update-config` when the autoupdate pull request was opened without a push token. Such a run posts a status but never pushes a fix and does not save the hook cache. |
| `permissions:` | The ceiling for the called workflow. The `pre-commit` job narrows it to `contents: read`; the `autofix` job uses all three scopes. In fork pull request runs GitHub makes every scope read-only anyway. |
| `concurrency` | One check per pull request (or per ref for pushes). A newer push cancels the older run, both jobs included. A cancelled run posts no status for the superseded commit. |
| `uses: ...check.yml@v2` | The reusable workflow and its version. See [Versioning](#versioning). |
| `runs-on`, `runner-group`, `runner-labels` | Where the `pre-commit` job runs, from the repository or organisation variables, falling back to GitHub-hosted `ubuntu-latest`. See [runners.md](runners.md). |
| `fix-runs-on`, `fix-runner-group`, `fix-runner-labels` | Where the `autofix` job runs: the `CROPSHARE_FIX_*` variables, falling back to the hooks job's settings. |
| `secrets:` | The optional push token or GitHub App, used by the `autofix` job with `retrigger: always` and when the fix workflow re-runs this workflow for a fork. Missing secrets are passed as empty strings. |

The run shows two check runs, **`cropshare / pre-commit`** and **`cropshare / autofix`** (caller job
id `cropshare`, called job names `pre-commit` and `autofix`). Do not make either the required
check; require the `cropshare/pre-commit` commit status instead (see
[Required check](tokens-and-security.md#required-check)).

### `cropshare-fix.yml` (fix)

```yaml
name: cropshare fix

on:
  workflow_run:
    workflows: [cropshare]
    types: [completed]
  issue_comment:
    types: [created]
  schedule:
    - cron: '17 6 * * 1'
  workflow_dispatch:
    inputs:
      pull-request:
        description: Pull request number to check and fix now (with history rewrite); leave 0 to run autoupdate
        type: number
        default: 0

permissions:
  contents: write
  statuses: write
  actions: write
  pull-requests: write
  issues: write

jobs:
  cropshare:
    uses: cropshareci/hooks/.github/workflows/fix.yml@v2
    with:
      runs-on: ${{ vars.CROPSHARE_RUNS_ON || '"ubuntu-latest"' }}
      runner-group: ${{ vars.CROPSHARE_RUNNER_GROUP }}
      runner-labels: ${{ vars.CROPSHARE_RUNNER_LABELS }}
      fix-runs-on: ${{ vars.CROPSHARE_FIX_RUNS_ON || vars.CROPSHARE_RUNS_ON || '"ubuntu-latest"' }}
      fix-runner-group: ${{ vars.CROPSHARE_FIX_RUNNER_GROUP || (vars.CROPSHARE_FIX_RUNS_ON == '' && vars.CROPSHARE_RUNNER_GROUP || '') }}
      fix-runner-labels: ${{ vars.CROPSHARE_FIX_RUNNER_LABELS || (vars.CROPSHARE_FIX_RUNS_ON == '' && vars.CROPSHARE_RUNNER_LABELS || '') }}
      dispatch-pr: ${{ inputs.pull-request || 0 }}
    secrets:
      push-token: ${{ secrets.CROPSHARE_PUSH_TOKEN }}
      app-client-id: ${{ secrets.CROPSHARE_APP_CLIENT_ID }}
      app-private-key: ${{ secrets.CROPSHARE_APP_PRIVATE_KEY }}
```

The `pull-request` input and the `dispatch-pr` line are in the template from the release after
v2.2.0.

| Line | Why |
| --- | --- |
| `workflow_run: workflows: [cropshare] types: [completed]` | Starts the `fork` job after every completed run of the workflow named `cropshare`. It only acts on runs for fork pull requests that concluded `success` (it posts the status) or `failure` (it starts a re-run). After any failed pull request check, the `notice` job comments on a history rewrite if one was made. |
| `issue_comment: types: [created]` | Starts the `command` job for `cropshare autofix` and `cropshare run` comments, and after an `autofix` re-run the `notice` job. Comments on issues are filtered out by the job condition. |
| `schedule: cron: '17 6 * * 1'` | Starts the `autoupdate` and `prune` jobs every Monday at 06:17 UTC. `prune` deletes expired [history rewrite records](history-rewrite.md#in-the-fix-workflow). `autoupdate_schedule: monthly` or `quarterly` is enforced by the command, which skips runs that are not due (see [autoupdate.md](autoupdate.md)). |
| `workflow_dispatch:` with `pull-request` | Left at `0`: runs `autoupdate` and `prune` by hand; a manual run ignores `autoupdate_schedule` and `ci.autoupdate: false`. Set to a pull request number: checks and fixes that pull request now, with autofix forced (the `dispatch` and `dispatch-autofix` jobs), like a `cropshare autofix` comment. |
| `dispatch-pr: ${{ inputs.pull-request \|\| 0 }}` | Passes that number to `fix.yml`. |
| `permissions:` | The union of what the jobs in `fix.yml` request. A called workflow can only lower the permissions its caller grants, so every scope a job asks for must be granted here or the workflow fails to start. Each job then narrows it (see [fix.yml jobs](#jobs-1)). |
| `runs-on`, `runner-group`, `runner-labels` | Where the `pre-commit` job of a re-run (fork fix or `cropshare autofix` comment) runs. This workflow sees your variables even for forks, so fork code runs on these runners in a re-run. |
| `fix-runs-on`, `fix-runner-group`, `fix-runner-labels` | Where the trusted jobs run: `fork`, `command`, `notice`, `prune`, `autoupdate`, and the `autofix` job of a re-run. |
| `secrets:` | Maps your repository or organisation secrets to the three optional secrets of `fix.yml`. |

If you changed `image`, `sandbox` or `sandbox-image` in `cropshare.yml`, set `check-image`,
`sandbox` and `sandbox-image` to the same values here, so re-runs use them too. The same goes for
`install-timeout` and `run-timeout` (default 900 seconds each), which `fix.yml` passes to both
re-runs. Re-runs restore no hook cache, so their installs take longer; raise `install-timeout` here
if they time out.

To stop the fix workflow from handling fork checks at all, add `fork-autofix: false` under
`with:`. Fork pull requests then only get their own, read-only check run, with no
`cropshare/pre-commit` status, and fixes for them come only from a `cropshare autofix` comment.

### `cropshare-single.yml` (one file)

An alternative to the two templates above, available from 2.2.0. Copy
[`templates/cropshare-single.yml`](../templates/cropshare-single.yml) to
`.github/workflows/cropshare.yml` and delete `cropshare.yml` and `cropshare-fix.yml` from the
two-file setup if you had them: both setups would act on the same pull requests.
[`examples/notebooks-single-file`](../examples/notebooks-single-file/README.md) is a complete
example.

> **Requirement on public repositories.** GitHub blocks `pull_request_target` on public
> repositories by default ([default policy](https://gh.io/securely-using-pull_request_target#default-policy-for-pull_request_target)).
> The template works as installed on private and internal repositories. On a public repository it
> needs an Actions policy (Settings, Actions, Policies, New policy, enforcement Active, Restrict
> events) whose event allowlist includes `pull_request`, `pull_request_target`, `push`,
> `issue_comment`, `schedule` and `workflow_dispatch`, plus `workflow_run` if the policy also
> covers two-file setups. Without it, every pull request event gives a `startup_failure` run and
> fork pull requests get no check, status or fix. Public repositories that do not want the policy
> should use the two-file templates; see
> [Getting started](getting-started.md#option-b-one-file) and
> [Troubleshooting](troubleshooting.md#startup_failure-on-every-pull-request-with-the-single-file-template).

| Part | Value |
| --- | --- |
| `name` | `cropshare` |
| Triggers | `pull_request`, `pull_request_target`, `push` to `main` or `master`, `issue_comment` (`created`), weekly `schedule` (`17 6 * * 1`), and `workflow_dispatch` with a `task` choice input, `check` (default), `autofix` or `autoupdate`, and a `pull-request` number input (`autofix` and `pull-request` from the release after v2.2.0) |
| `permissions` | `contents: write`, `statuses: write`, `actions: write`, `pull-requests: write`, `issues: write`: the union of what the jobs need. Each job, and each job inside the reusable workflows, narrows them. |
| Secrets | the same three, from `CROPSHARE_PUSH_TOKEN`, `CROPSHARE_APP_CLIENT_ID` and `CROPSHARE_APP_PRIVATE_KEY`, passed to `check`, `fork` and `fix` |
| Variables | the runner variables of [runners.md](runners.md#organisation-and-repository-variables), plus `CROPSHARE_FORK_AUTOFIX` |

| Job | Calls | Runs when | Does |
| --- | --- | --- | --- |
| `check` | `check.yml@v2` | `pull_request` from the same repository; `push`; `workflow_dispatch` with `task: check` | The normal check: read-only `pre-commit` job, then the `autofix` job pushes fixes (with `GITHUB_TOKEN`, `retrigger: never`) and posts `cropshare/pre-commit`. Permissions `contents: write`, `statuses: write`, `pull-requests: read`. Job-level concurrency group `cropshare-check-<pull request number or ref>`, `cancel-in-progress: true`. |
| `fork` | `check.yml@v2` with `pr`, `head-sha`, `base-sha` from the event, `retrigger: always` and `push-fixes: ${{ vars.CROPSHARE_FORK_AUTOFIX != 'false' }}` | `pull_request_target` from a fork, always | Checks the fork's head commit, posts `cropshare/pre-commit` and, unless `CROPSHARE_FORK_AUTOFIX` is `false`, pushes the fix to the fork with the push token, in one run. Because `head-sha` is set, it is isolated exactly like the fix workflow's [fork re-run](#jobs-1): the `pre-commit` job checks out with `allow-unsafe-pr-checkout`, read-only, with no secrets and no hook cache. Same permissions as `check`; concurrency group `cropshare-fork-<pull request number>`, `cancel-in-progress: true`. |
| `notice` | `fix.yml@v2` with `notice-pr` set to the pull request number | a `pull_request` or `pull_request_target` event, and `check` or `fork` concluded `failure` | Runs only the `notice` job of `fix.yml` (with `notice-pr` set, its `prune` and `autoupdate` jobs never start), which comments on any [history rewrite record](history-rewrite.md#in-the-fix-workflow) of the pull request. |
| `fix` | `fix.yml@v2` with `dispatch-pr: ${{ inputs.task == 'autofix' && (inputs.pull-request \|\| -1) \|\| 0 }}` | `issue_comment`, `schedule`, `workflow_dispatch` with `task: autoupdate` or `task: autofix` | `cropshare autofix` and `cropshare run` comments (with the notice after an `autofix` re-run), weekly autoupdate and record expiry (`prune records`). `task: autoupdate` forces autoupdate; `task: autofix` with a pull request number checks and fixes that pull request with autofix forced, and without one does nothing (`dispatch-pr: -1`). |

Things to know:

- **Two runs per pull request event.** GitHub starts one run for `pull_request` and one for
  `pull_request_target`. Only one of them applies (`check` for same-repository pull requests,
  `fork` for forks); the other finishes at once with every job skipped. This is expected.
- **Fork pull requests are fixed in one run.** The `fork` job replaces the two-file setup's
  `workflow_run` hop (fork check, then the fix workflow's `fork` and `fork autofix` jobs), so there
  is no read-only fork run first and no fix workflow to wait for. It needs a push token, and the
  pull request must allow edits by maintainers, as in the two-file setup.
- **`CROPSHARE_FORK_AUTOFIX`** is this template's counterpart of `fix.yml`'s `fork-autofix` input.
  The `fork` job always runs for fork pull requests and passes
  `push-fixes: ${{ vars.CROPSHARE_FORK_AUTOFIX != 'false' }}` to `check.yml`; variables are
  available in `pull_request_target` runs. With the repository or organisation variable set to
  `false`, fork pull requests are still checked, with the same read-only, isolated hooks job, and
  get the `cropshare/pre-commit` status, but nothing is pushed to them (and so no history rewrite
  and no notice). The fork's code still runs in the `pull_request_target` run, so this does not
  avoid `pull_request_target`; to avoid it entirely, use the two-file setup with
  `fork-autofix: false`.
- **`pull_request_target`** runs the workflow file from the default branch, in the context of the
  base repository, with its secrets and variables. Security scanners flag it; why it is safe here
  is in [Tokens and security](tokens-and-security.md#pull_request_target-in-the-single-file-template).
- **Where it must be.** `pull_request` runs use the pull request's own copy, but
  `pull_request_target`, `issue_comment` and `schedule` runs use the copy on the default branch, so
  fork fixes, comment commands and autoupdate start working once the file is merged there.
- **Renaming.** Nothing listens for this workflow by name, so its `name:` can change freely.
- **Manual runs.** Actions, cropshare, Run workflow: `task: check` checks the selected branch,
  `task: autoupdate` forces an autoupdate and prunes expired records, and `task: autofix` with
  `pull-request` set checks and fixes that pull request now, like a `cropshare autofix` comment.

The required status is still `cropshare/pre-commit`. Job names in the checks list start with the
job id, for example `check / pre-commit` and `fork / autofix`.

### `cropshare-single-private.yml` (private and internal repositories)

From the release after v2.2.0,
[`templates/cropshare-single-private.yml`](../templates/cropshare-single-private.yml) is the
single-file template without `pull_request_target` and without the `fork` job, for private and
internal repositories. [`examples/drop-in-private`](../examples/drop-in-private/README.md) is a
copy with the settings written in instead of variables.

| Job | Runs when | Difference from `cropshare-single.yml` |
| --- | --- | --- |
| `check` | every `pull_request` event (forks included), `push`, `workflow_dispatch` with `task: check` | Takes fork pull requests too, in their own `pull_request` run. |
| `notice` | a `pull_request` event, and `check` concluded `failure` | Needs only `check`. |
| `fix` | `issue_comment`, `schedule`, `workflow_dispatch` with `task: autoupdate` or `task: autofix` | None. |

- **One run per pull request event**, since `pull_request_target` is not used. For the same reason
  GitHub's default block on `pull_request_target` in public repositories does not apply, and no
  Actions policy is needed.
- **Fork pull requests** are rare in private repositories (the organisation must allow forking
  private repositories). They are checked; their `cropshare/pre-commit` status is posted only when
  the repository setting "Send write tokens to workflows from fork pull requests" is on, and fixes
  are not pushed to forks automatically. A `cropshare autofix` comment still re-runs the check
  with write access through the `fix` job, as in the other setups, and can push with a push token.
- `CROPSHARE_FORK_AUTOFIX` has no effect, as there is no `fork` job.

If the repository becomes public or starts taking fork pull requests, switch to
`cropshare-single.yml` or the two-file templates.

### Where each file must be

`cropshare.yml` runs on `pull_request` from the pull request's own copy, so adding it in a pull
request checks and fixes that pull request straight away. GitHub starts `workflow_run`,
`issue_comment` and `schedule` workflows only from the copy on the default branch, so fork fixes,
comment commands and autoupdate need `cropshare-fix.yml` merged there.

A same-repository pull request can change its own `cropshare.yml`, and with it what its check run
does with the write token. That is no different from any other workflow in the repository: anyone
who can push a branch can change workflows. Fork pull requests cannot use this, because their runs
get a read-only token and no secrets. The fix workflow always comes from the default branch, so a
pull request cannot change what it does.

### Allowed actions

If your organisation restricts which actions may run (Settings, Actions, General, "Allow
enterprise, and select non-enterprise, actions and reusable workflows"), allow:

- `cropshareci/hooks/.github/workflows/check.yml@*`, `cropshareci/hooks/.github/workflows/fix.yml@*`
  and `cropshareci/hooks/actions/setup@*`;
- `actions/checkout`, `actions/cache` and `actions/create-github-app-token` (covered by "Allow
  actions created by GitHub").

## `check.yml`

### Inputs

| Input | Type | Default | Meaning |
| --- | --- | --- | --- |
| `cropshare-version` | string | `''` | Git ref of `cropshareci/hooks` whose `cropshare` package to install. Empty installs the package shipped with the setup action of the same release (see [Versioning](#versioning)). |
| `runs-on` | string | `'"ubuntu-latest"'` | Runner selection for the `pre-commit` job as JSON: `"self-hosted"`, `["self-hosted","linux"]` or `{"group":"cropshare","labels":["linux"]}`. |
| `runner-group` | string | `''` | Runner group for the `pre-commit` job. When set it takes precedence over `runs-on`. |
| `runner-labels` | string | `''` | Labels required within that group: one label such as `linux`, or a JSON list such as `["linux","x64"]`. |
| `fix-runs-on` | string | `'"ubuntu-latest"'` | Runner selection for the `autofix` job, as JSON. |
| `fix-runner-group` | string | `''` | Runner group for the `autofix` job. When set it takes precedence over `fix-runs-on`. |
| `fix-runner-labels` | string | `''` | Labels required within that group, as for `runner-labels`. |
| `image` | string | `ghcr.io/pre-commit-ci/runner-image:latest-full` | Container image the `pre-commit` job runs in. An empty string runs it directly on the runner host. |
| `sandbox` | string | `none` | `none` runs hooks in the job environment. `docker` runs them in a network-less container; it needs Docker on the host, so set `image: ''`. |
| `sandbox-image` | string | `ghcr.io/pre-commit-ci/runner-image:latest-full` | Image used for the Docker sandbox. |
| `install-timeout` | number | `900` | Seconds allowed for `pre-commit install-hooks`. |
| `run-timeout` | number | `900` | Seconds allowed for each `pre-commit run`. |
| `retrigger` | string | `never` | `never` pushes same-repository fixes with `GITHUB_TOKEN` and posts the status itself; `always` pushes with the push token so CI runs again. See [Retriggering](tokens-and-security.md#retriggering). |
| `pr` | number | `0` | Pull request number, when called from the fix workflow rather than a `pull_request` event. |
| `head-sha` | string | `''` | Commit to check, when called from the fix workflow. |
| `base-sha` | string | `''` | Base commit of the pull request, when called from the fix workflow. |
| `force-autofix` | boolean | `false` | Push the fix even when `autofix_prs` is false and skip the loop guard. Set by the `cropshare autofix` comment. |
| `push-fixes` | boolean | `true` | Push fixes at all. `false` makes the `autofix` job run `cropshare autofix --report-only`: it posts `cropshare/pre-commit` and pushes nothing, not even a history rewrite. The single-file template's `fork` job sets it from `CROPSHARE_FORK_AUTOFIX`. |

`pr`, `head-sha`, `base-sha` and `force-autofix` are for `fix.yml` (the single-file template's
`fork` job also sets `pr`, `head-sha`, `base-sha` and `push-fixes`); leave them unset in the
two-file `cropshare.yml`.

### Secrets

All optional.

| Secret | Template maps it from | Meaning |
| --- | --- | --- |
| `push-token` | `CROPSHARE_PUSH_TOKEN` | Personal access token used to push fixes to forks or with `retrigger: always`. |
| `app-client-id` | `CROPSHARE_APP_CLIENT_ID` | GitHub App client ID. With `app-private-key`, an installation token replaces `push-token`. |
| `app-private-key` | `CROPSHARE_APP_PRIVATE_KEY` | GitHub App private key. |

Only the `autofix` job uses them. The workflow-level `permissions` is `{}`; each job declares its
own.

### Jobs

**`hooks`** (display name `pre-commit`)

| | |
| --- | --- |
| Runs when | always, on whatever event started the caller |
| `runs-on` | `{group, labels}` from `runner-group` and `runner-labels` when the group is set, else `fromJSON(inputs.runs-on)` |
| `container` | `${{ inputs.image }}` (empty means the host; see [Container or host](#container-or-host)) |
| `permissions` | `contents: read` |
| Shell | `bash` |
| Secrets | none |
| Outputs | `result`, `fix`, `fix-too-large` |

Steps:

1. **Check out the commit under test.** `actions/checkout` (pinned by SHA) at
   `inputs.head-sha || github.event.pull_request.head.sha || github.sha`, `fetch-depth: 1`, with
   `allow-unsafe-pr-checkout: ${{ inputs.head-sha != '' }}`. `actions/checkout` refuses to check
   out fork pull request code in `workflow_run` and `pull_request_target` workflows unless that
   option is set; it is set only for the re-runs started by the fix workflow, which are the only
   callers that pass `head-sha` (see
   [Fork code in fix-workflow re-runs](tokens-and-security.md#fork-code-in-fix-workflow-re-runs)).
   The default `persist-credentials` is kept; see
   [the read-only token](tokens-and-security.md#the-read-only-token-in-the-hooks-job).
2. **Set up cropshare.** `cropshareci/hooks/actions/setup` with `version: ${{ inputs.cropshare-version }}`
   (see [The setup action](#the-setup-action)).
3. **Prepare paths.** Writes `PRE_COMMIT_HOME=$RUNNER_TEMP/cropshare-pre-commit` and
   `CROPSHARE_ARTIFACT_DIR=$RUNNER_TEMP/cropshare-fix` (the directory the fix files are written to)
   to `GITHUB_ENV`. These come from the shell's `$RUNNER_TEMP` because `${{ runner.temp }}` gives
   the host path inside container jobs.
4. **Restore hook environments** (`id: cache`). `actions/cache/restore` of `PRE_COMMIT_HOME` with the
   [cache key](#cache-key) below. Skipped when `head-sha` is set, that is in the fix workflow's
   re-runs, so fork code never sees the default branch's cache.
5. **Run hooks** (`id: run`). `cropshare run` with `--pr` (`inputs.pr`, else the pull request
   number, else `0`), `--base-sha` (`inputs.base-sha`, else the pull request base, else
   `github.event.before`, the commit before a push, else empty),
   `--artifact-dir "$CROPSHARE_ARTIFACT_DIR"`, `--sandbox`, `--image` (from `sandbox-image`),
   `--install-timeout` and `--run-timeout`. It sets `GIT_CONFIG_COUNT=1`,
   `GIT_CONFIG_KEY_0=safe.directory`, `GIT_CONFIG_VALUE_0=*` so git trusts the workspace when the
   container user differs from the checkout's owner. A missing or invalid
   `.pre-commit-config.yaml` is reported here as `result=error`, with an error annotation and the
   message in the summary. The step fails when the hooks fail or error, which fails the job.
6. **Save hook environments.** `actions/cache/save` under the primary key when `head-sha` is not
   set, the event is `pull_request` or `push`, there was no exact cache hit, and the result is
   `passed` or `failed`. Failing runs still save the cache; runs that ended in `error` do not, and
   neither do `workflow_dispatch` runs or the re-runs started by the fix workflow.
7. **Return file ownership to the runner user.** Only when `image` is not empty: if the step runs
   as root and the runner workspace is not owned by root, `chown -R` the workspace and
   `$RUNNER_TEMP` back to the workspace owner so a persistent self-hosted runner can clean them
   up for the next job. Errors are ignored.

Job outputs:

| Output | Value |
| --- | --- |
| `result` | `passed`, `failed` or `error` (including a missing or invalid configuration); empty only when the job failed before the hook run, for example at checkout |
| `fix` | base64 of a zip holding `cropshare.json`, `cropshare.patch` and, for a history rewrite, `cropshare-rewrite.bundle` and `cropshare-remaining.patch`; empty when there is nothing to fix. Format in [architecture.md](architecture.md#the-fix-hand-over). |
| `fix-too-large` | `true` when the encoded fix exceeded 900,000 bytes and was left out of `fix` |

**`autofix`**

| | |
| --- | --- |
| Needs | `hooks` |
| Runs when | `always()` and the `hooks` job concluded `success` or `failure` (not when it was cancelled or skipped) |
| `runs-on` | `{group, labels}` from `fix-runner-group` and `fix-runner-labels` when the group is set, else `fromJSON(inputs.fix-runs-on)` |
| `container` | none: runs on the runner host |
| `permissions` | `contents: write`, `statuses: write`, `pull-requests: read` |
| Secrets | `push-token`, `app-client-id`, `app-private-key` |

The job never checks out or runs repository code. Steps:

1. **Set up cropshare**, as in the `hooks` job.
2. **Create GitHub App token** (`id: app-token`). `actions/create-github-app-token` (pinned by SHA)
   with `client-id` and `private-key` from the secrets. Runs only when
   `env.CROPSHARE_APP_CLIENT_ID != ''`; the job copies the `app-client-id` secret into that job
   environment variable because secrets cannot be tested in a step `if`.
3. **Post status and push the fix.**
   `cropshare autofix [--force] [--report-only] --expected-sha <sha> --pr <n> --result <result> --retrigger <retrigger> --app-slug <slug>`,
   with `--force` when `force-autofix` is true and `--report-only` when `push-fixes` is false.

| Variable | Value |
| --- | --- |
| `GITHUB_TOKEN` | `github.token` |
| `CROPSHARE_PUSH_TOKEN` | `steps.app-token.outputs.token \|\| secrets.push-token` (the App token wins) |
| `CROPSHARE_APP_SLUG` | `steps.app-token.outputs.app-slug`, so commits are authored as `<app-slug>[bot]` |
| `CROPSHARE_FIX`, `CROPSHARE_FIX_TOO_LARGE`, `CROPSHARE_RESULT` | the `hooks` job outputs |
| `CROPSHARE_PR` | `inputs.pr`, else the pull request number, else `0` |
| `CROPSHARE_EXPECTED_SHA` | `inputs.head-sha`, else the pull request head, else `github.sha` |

What it does:

| Situation | Status on the checked commit | Push |
| --- | --- | --- |
| `result` is `passed` | `success` | none |
| `result` is `failed`, no fix | `failure` | none |
| `result` is `error` | `error` | none |
| `result` is empty | none | none |
| Push or `workflow_dispatch` run with a fix | `failure` | none: fixes are only pushed to pull requests |
| Same-repository pull request with a fix | `failure` | the fix, then a status on the new head unless the push retriggers CI |
| Fork pull request, in the fork's own run | not posted (read-only token, a warning) | none: the fix workflow handles it |
| Fork pull request, in a re-run from the fix workflow | `failure` | the fix, with the push token |

Declining to push (pull request closed or moved, `autofix_prs: false`, missing push token, loop
guard, and so on) is a notice, not a failure. See [cli.md](cli.md#cropshare-autofix).

### Outputs

`check.yml` declares no `workflow_call` outputs. Its results are the `cropshare/pre-commit`
status, the step summaries of both jobs, the job conclusions (`pre-commit` succeeds only when every
hook passed) and any pushed commit. No artifacts are uploaded.

### Cache key

```text
cropshare-${{ runner.os }}-${{ runner.arch }}-${{ inputs.image || 'host' }}-${{ inputs.sandbox }}-${{ inputs.sandbox-image }}-${{ hashFiles('.pre-commit-config.yaml') }}
```

with the restore prefix (everything up to and including the last `-` before the hash):

```text
cropshare-${{ runner.os }}-${{ runner.arch }}-${{ inputs.image || 'host' }}-${{ inputs.sandbox }}-${{ inputs.sandbox-image }}-
```

A change to `.pre-commit-config.yaml` restores the newest cache with the same prefix and saves a
new entry under the new hash. With `sandbox: docker`, environments are stored inside the cache in a
subdirectory named after a SHA-256 of the configuration's `repos` and `default_language_version`.
GitHub scopes caches written by pull request runs to that pull request, so a pull request cannot
replace the default branch's cache.

### Container or host

```yaml
container: ${{ inputs.image }}
```

When a job's `container` evaluates to an empty string, the GitHub Actions runner treats the job as
having no container (its template converter returns no container for an empty string or an empty
`image`, which exists so matrix jobs can switch containers off). So `image: ''` runs the job on the
runner host. This is the simplest form that actionlint accepts; it needs no `fromJSON`
construction of a container object, and `${{ inputs.image || null }}` would add nothing.

| `image` | `pre-commit` job runs | Needs |
| --- | --- | --- |
| default (`ghcr.io/pre-commit-ci/runner-image:latest-full`) | in that container | Docker on a Linux runner; the image brings Python, `pre-commit` and common toolchains |
| another image | in that container | the image must have `bash`, `python3` with `venv` or `virtualenv`, and `git` |
| `''` | on the runner host | `python3` with `venv` or `virtualenv`, `git`, and the toolchains your hooks use |

`sandbox: docker` needs the Docker CLI and daemon, which the job container does not have, so use it
with `image: ''`:

```yaml
jobs:
  cropshare:
    uses: cropshareci/hooks/.github/workflows/check.yml@v2
    with:
      image: ''
      sandbox: docker
```

Keep the template's other `with:` and `secrets:` lines. What the sandbox isolates is described in
[runners.md](runners.md#docker-sandbox).

## `fix.yml`

### Inputs

| Input | Type | Default | Meaning |
| --- | --- | --- | --- |
| `cropshare-version` | string | `''` | As for `check.yml`. Also passed to the `check.yml` re-runs. |
| `fix-runs-on` | string | `'"ubuntu-latest"'` | Runner selection for the trusted jobs, as JSON. |
| `fix-runner-group` | string | `''` | Runner group for the trusted jobs. When set it takes precedence over `fix-runs-on`. |
| `fix-runner-labels` | string | `''` | Labels required within that group: one label or a JSON list. |
| `runs-on` | string | `'"ubuntu-latest"'` | Runner selection, as JSON, for the `pre-commit` job when a fork fix or a `cropshare autofix` comment re-runs the check. |
| `runner-group` | string | `''` | Runner group for that job. When set it takes precedence over `runs-on`. |
| `runner-labels` | string | `''` | Labels required within that group. |
| `check-image` | string | `ghcr.io/pre-commit-ci/runner-image:latest-full` | Container image for that job (passed as `image`). An empty string runs it on the runner host. |
| `sandbox` | string | `none` | `none` or `docker`, for that job. |
| `sandbox-image` | string | `ghcr.io/pre-commit-ci/runner-image:latest-full` | Image for the Docker sandbox of that job. |
| `dispatch-pr` | number | `0` | From the release after v2.2.0. When the workflow is started by hand, the pull request to check and fix now with autofix forced (the `dispatch` and `dispatch-autofix` jobs). `0` runs autoupdate and `prune records` instead, as before; a negative number runs neither (the single-file templates pass `-1` for `task: autofix` without a number). Ignored for other events. |
| `notice-pr` | number | `0` | Pull request to post [history rewrite notices](history-rewrite.md#in-the-fix-workflow) for, set by the single-file template's `notice` job after its check. When greater than `0`, the `notice` job runs for that pull request whatever the event, and the `prune` and `autoupdate` jobs, which otherwise run on `workflow_dispatch`, are skipped, so a notice call never starts them. `0` leaves the notice to the `workflow_run` and comment paths. |
| `fork-autofix` | boolean | `true` | Post the status for passing fork checks, and re-check failed ones with write access and push their fixes with the push token. `false` turns the `fork` and `fork autofix` jobs off: fork pull requests then only get their own check run. |
| `install-timeout` | number | `900` | Seconds allowed for installing hook environments in the `pre-commit` job of both re-runs. |
| `run-timeout` | number | `900` | Seconds allowed for each `pre-commit run` in that job. |
| `workflow` | string | `''` | Optional file name of the check workflow for `cropshare run`. Empty finds the check run for the commit by the reusable workflow it calls. |
| `retrigger` | string | `never` | Passed to the check when a `cropshare autofix` comment or a manual autofix (`dispatch-pr`) re-runs it. Fork re-runs always use `always`. |
| `autoupdate` | boolean | `true` | From the release after v2.2.0. `false` skips the `autoupdate` job on scheduled runs, for repositories whose hook revisions are updated by Renovate or Dependabot; manual `workflow_dispatch` runs still update the hooks. Only that job is affected: `prune records`, comment commands and fork fixes run as before. `ci.autoupdate: false` in `.pre-commit-config.yaml` does the same per repository; see [Autoupdate](autoupdate.md#turning-autoupdate-off). |
| `autoupdate-sandbox` | string | `none` | `none` or `docker`: where `pre-commit autoupdate` runs. |
| `image` | string | `ghcr.io/pre-commit-ci/runner-image:latest-full` | Image used when `autoupdate-sandbox` is `docker`. |

### Secrets

The same three optional secrets as `check.yml`: `push-token`, `app-client-id`, `app-private-key`.
They are used by autoupdate and passed on to the `check.yml` re-runs. The workflow-level
`permissions` is `{}`; each job declares its own.

### Jobs

Every job that runs steps runs on the trusted runner (`fix-runner-group` and `fix-runner-labels`,
else `fromJSON(inputs.fix-runs-on)`), with no container, and starts with **Set up cropshare**.

**`fork`**

| | |
| --- | --- |
| Runs when | `fork-autofix` is true, and the event is a `workflow_run` of a `pull_request` run that concluded `success` or `failure` and whose head repository is not this repository |
| `permissions` | `pull-requests: read`, `statuses: write` |
| Last step | **Find the fork pull request**: `cropshare fork` |
| Outputs | `pr`, `head-sha`, `base-sha`; empty after a passing check, or when no open pull request matches the fork's repository, branch and commit |

After a passing fork check, `cropshare fork` posts `cropshare/pre-commit` `success` on the fork's
head commit itself, linking the fork's run, and starts no re-run. After a failing check it finds
the pull request for `fork-fix`.

**`fork-fix`** (display name `fork autofix`)

| | |
| --- | --- |
| Needs | `fork`, and runs only when it found a pull request |
| `permissions` | `contents: write`, `statuses: write`, `pull-requests: read` |
| Calls | `cropshareci/hooks/.github/workflows/check.yml` at the same version |
| With | the runner, image, sandbox and timeout inputs above, `cropshare-version`, `pr`, `head-sha`, `base-sha`, and `retrigger: always` |
| Secrets | all three |

The re-run's `pre-commit` job checks out the fork's commit with `allow-unsafe-pr-checkout` and runs
it read-only, with no secrets and without the hook cache (no restore, no save). Its `autofix` job
posts `cropshare/pre-commit` on the fork's commit and pushes the fix to the fork with the push token (the pull request must allow edits from maintainers). Without
a push token it declines with "pushing to a fork needs a push token (CROPSHARE_PUSH_TOKEN)".

**`command`**

| | |
| --- | --- |
| Runs when | `issue_comment`, action `created`, the issue is a pull request, and the comment body starts with `cropshare ` |
| `permissions` | `actions: write`, `contents: read`, `issues: write`, `pull-requests: write` |
| Last step | **Handle the comment**: `cropshare command --workflow <workflow>` |
| Outputs | `command`, `pr`, `head-sha`, `base-sha` |

`actions: write` is for re-running check runs, `issues: write` for reactions and reply comments.
Because the job condition looks at the start of the body, the command must be the first thing in
the comment. See [comment-commands.md](comment-commands.md).

**`comment-autofix`** (display name `comment autofix`)

| | |
| --- | --- |
| Needs | `command`, and runs only when the command is `autofix` and a pull request was found |
| `permissions` | `contents: write`, `statuses: write`, `pull-requests: read` |
| Calls | `check.yml` at the same version |
| With | as for `fork-fix`, but with `retrigger: ${{ inputs.retrigger }}` and `force-autofix: true` |

**`dispatch`** (display name `manual pull request`) and **`dispatch-autofix`** (display name `manual autofix`)

From the release after v2.2.0.

| | |
| --- | --- |
| Runs when | `workflow_dispatch` with `dispatch-pr` greater than `0`; `dispatch-autofix` needs `dispatch` and runs when it found the pull request |
| `permissions` | `dispatch`: `pull-requests: read`. `dispatch-autofix`: `contents: write`, `statuses: write`, `pull-requests: read` |
| `dispatch` last step | **Find the pull request**: `cropshare pull-request --pr <dispatch-pr>`, which fails unless the pull request is open, and outputs `pr`, `head-sha`, `base-sha` |
| `dispatch-autofix` calls | `check.yml` at the same version, as for `comment-autofix`: `retrigger: ${{ inputs.retrigger }}` and `force-autofix: true` |

The result is the same as a `cropshare autofix` comment: the check runs on the pull request's head
with autofix forced, including a history rewrite, the status and the notice. Starting a workflow by
hand needs write access to the repository, so there is no separate authorisation check.

**`notice`**

| | |
| --- | --- |
| Needs | `fork`, `fork-fix`, `command`, `comment-autofix`, `dispatch`, `dispatch-autofix`; runs with `always()` once they have finished or been skipped |
| Runs when | `notice-pr` is greater than `0`, or the event is a `workflow_run` of a `pull_request` run that concluded `failure` (same-repository or fork), or the comment command was `autofix`, or `dispatch` found a pull request |
| `permissions` | `contents: read`, `pull-requests: write` |
| Last step | **Explain history rewrites**: `cropshare notice --pr <N>`, with `notice-pr`, else the number from `fork`, else `command`, else `dispatch`, else the `workflow_run` event's first pull request |

It posts one pull request comment per [history rewrite record](history-rewrite.md#in-the-fix-workflow)
that has none yet, so a run without a rewrite posts nothing. It only runs after a failed check,
because a rewrite only happens after one. Failures are warnings; the job does not fail.

**`prune`** (display name `prune records`)

| | |
| --- | --- |
| Runs when | `inputs.notice-pr == 0 && (github.event_name == 'schedule' \|\| (github.event_name == 'workflow_dispatch' && inputs.dispatch-pr == 0))`: never in a notice call or a manual autofix |
| `permissions` | `contents: write`, `pull-requests: read` |
| Last step | **Delete expired history rewrite records**: `cropshare prune` |

Deletes the history rewrite records of pull requests closed for at least
[`history_rewrite_record_days`](configuration.md#history_rewrite_record_days), and of pull requests
that no longer exist. With the template's weekly schedule, records are pruned once a week.

**`autoupdate`**

| | |
| --- | --- |
| Runs when | `inputs.notice-pr == 0 && ((github.event_name == 'schedule' && inputs.autoupdate) \|\| (github.event_name == 'workflow_dispatch' && inputs.dispatch-pr == 0))`: never in a notice call or a manual autofix, and on the schedule only when the `autoupdate` input is `true` |
| `permissions` | `contents: write`, `pull-requests: write` |
| `concurrency` | `cropshare-autoupdate`, `cancel-in-progress: false` |
| Steps | **Set up cropshare**, **Create GitHub App token** (as in the `autofix` job), **Update hook revisions**: `cropshare autoupdate [--force] --sandbox <autoupdate-sandbox> --image <image> --app-slug <slug>`, with `--force` added for `workflow_dispatch` |

On scheduled runs the command itself also stops when the base branch's configuration has
`ci.autoupdate: false`; manual runs pass `--force` and update anyway.
See [autoupdate.md](autoupdate.md#turning-autoupdate-off).

### Outputs

`fix.yml` declares no outputs and uploads no artifacts. Each job writes a step summary, and the
commands set step outputs that are listed in [cli.md](cli.md).

## The setup action

[`actions/setup/action.yml`](../actions/setup/action.yml) is a composite action that every job
references as `cropshareci/hooks/actions/setup@<ref>` (see [Versioning](#versioning)). It:

1. creates a virtual environment at `$RUNNER_TEMP/cropshare-venv` with `python3 -m venv`, falling
   back to `python3 -m virtualenv`;
2. installs `cropshare` into it with pip: when `version` is empty, from the copy of this repository
   that GitHub downloaded for the action; otherwise
   `cropshare @ git+${GITHUB_SERVER_URL}/${GITHUB_ACTION_REPOSITORY}@<version>`;
3. adds the `hooks` extra (which installs `pre-commit`) only when no `pre-commit` is already on
   `PATH`, so the runner image's own `pre-commit` is used when there is one;
4. prepends the venv's `bin` to `GITHUB_PATH` and checks that `cropshare --help` runs.

Installing needs network access to PyPI for the dependencies (`cfgv`, `pyyaml`,
`pre-commit-ci-config`, and `pre-commit` when added), and to GitHub plus `git` when `version` is set.

## Versioning

Release commits point the internal references of the workflows at their own release tag: the setup
action (`cropshareci/hooks/actions/setup@vX.Y.Z`) in both workflows, and `check.yml@vX.Y.Z` inside
`fix.yml`. With `cropshare-version` empty, the setup action installs the Python package shipped
with it. So a release tag or a release commit SHA pins the workflows and the Python code together.
On `main` the internal references are `@main`.

| Reference | Behaviour |
| --- | --- |
| `@v2.0.0` | An immutable GitHub release: the tag cannot be moved or deleted, so the workflows and the code they install never change. |
| `@v2` | A moving tag that follows the latest 2.x.y release. You get fixes and features without editing your workflows. This is what the templates use. |
| `@<release commit SHA>` | The same as the release tag, pinned by commit. Dependabot (`package-ecosystem: github-actions`) can keep such pins current in your repository. |
| `@main` with `cropshare-version: main` | Runs unreleased code from the default branch, for trying a change before it is released. |

A SHA of a commit on `main` that is not a release commit pins the workflow files only: their
internal references say `@main`, so the setup action and the Python code follow `main`. Set
`cropshare-version` to the same SHA to pin the code too.

**`cropshare-version`.** Empty (the default) installs the package shipped with the setup action of
the same release. A ref (tag, branch or SHA) makes pip install the package from GitHub at that
ref; its dependencies still resolve from PyPI.

**Unreleased code.** Reference both workflows at `@main` and set `cropshare-version: main`:

```yaml
jobs:
  cropshare:
    uses: cropshareci/hooks/.github/workflows/check.yml@main
    with:
      cropshare-version: main
```

Do the same in `cropshare-fix.yml`, and keep the templates' other `with:` and `secrets:` lines.

How releases are made is described in [development.md](development.md#release-process).
