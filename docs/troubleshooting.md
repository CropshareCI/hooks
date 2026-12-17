# Troubleshooting

Common problems, each with its symptom, cause and fix. Most messages quoted here appear as
annotations on the workflow run or in a job's step summary.

- [The workflow fails to start after upgrading from v1](#the-workflow-fails-to-start-after-upgrading-from-v1)
- [Jobs stay queued and never start](#jobs-stay-queued-and-never-start)
- [Fork pull requests do not run on your runners](#fork-pull-requests-do-not-run-on-your-runners)
- ["Workflow awaiting approval" after an autofix push](#workflow-awaiting-approval-after-an-autofix-push)
- [`cropshare run` says no check run was found](#cropshare-run-says-no-check-run-was-found)
- [The check on a fork pull request does not push the fix](#the-check-on-a-fork-pull-request-does-not-push-the-fix)
- [Status not posted in a fork's own run](#status-not-posted-in-a-forks-own-run)
- [Autofix does not push to a fork pull request](#autofix-does-not-push-to-a-fork-pull-request)
- [The fork re-run fails with "Refusing to check out fork pull request code"](#the-fork-re-run-fails-with-refusing-to-check-out-fork-pull-request-code)
- [The fix is too large to hand over](#the-fix-is-too-large-to-hand-over)
- [Autoupdate fails with "GitHub Actions is not permitted to create or approve pull requests"](#autoupdate-fails-with-github-actions-is-not-permitted-to-create-or-approve-pull-requests)
- [Push rejected for files under .github/workflows](#push-rejected-for-files-under-githubworkflows)
- [Autofix stops with "not fixing again to avoid a loop"](#autofix-stops-with-not-fixing-again-to-avoid-a-loop)
- [Configuration validation errors](#configuration-validation-errors)
- [Installing hooks timed out](#installing-hooks-timed-out)
- [git reports "dubious ownership"](#git-reports-dubious-ownership)
- [Fork fixes, comment commands or autoupdate never run](#fork-fixes-comment-commands-or-autoupdate-never-run)
- [The required check never passes on fix commits](#the-required-check-never-passes-on-fix-commits)
- [Autofix stops with "has moved past"](#autofix-stops-with-has-moved-past)
- [No pull request comment after a history rewrite](#no-pull-request-comment-after-a-history-rewrite)
- [Two runs for every pull request event](#two-runs-for-every-pull-request-event)
- [Fixes pushed twice, or two sets of checks](#fixes-pushed-twice-or-two-sets-of-checks)
- [startup_failure on every pull request with the single-file template](#startup_failure-on-every-pull-request-with-the-single-file-template)

## The workflow fails to start after upgrading from v1

**Symptom.** After pointing `uses:` at `@v2`, the **cropshare** run fails immediately with an error
that the nested job `autofix` is requesting permissions (`contents: write`, `statuses: write`) it
is not allowed.

**Cause.** The v1 `cropshare.yml` grants only `contents: read`. In v2 the check run contains the
autofix job, and a called workflow cannot ask for more than its caller grants.

**Fix.** Replace both workflow files with the v2 templates. See
[Upgrading from v1](migrating-from-pre-commit-ci.md#upgrading-from-cropshare-hooks-v1).

## Jobs stay queued and never start

**Symptom.** The `cropshare / pre-commit` or `cropshare / autofix` job sits in "Queued" or
"Waiting for a runner to pick up this job", for example with the label `self-hosted`.

**Cause.** No online runner matches the selection. Either the runner variables
(`CROPSHARE_RUNNER_GROUP`, `CROPSHARE_RUNS_ON` and their `FIX` counterparts) name labels or a group
that no available runner has, or the runner group does not allow this repository, or the repository
is public and the group does not have "Allow public repositories" enabled. Fork pull requests can
also queue when you replaced the template's fallback with self-hosted labels: forks receive no
configuration variables, so they always use the fallback (see the next section).

**Fix.** Check the variables at repository and organisation level (a repository variable overrides
the organisation one; a runner group variable overrides `CROPSHARE_RUNS_ON`), and that a runner with
all the requested labels is online and idle. Check the runner group's repository access and public
repository setting. Cancel the stuck run and re-run it once a runner is available. To go back to
GitHub-hosted runners, delete the variables. See [Runners](runners.md).

## Fork pull requests do not run on your runners

**Symptom.** Pull requests from forks run the check on GitHub-hosted `ubuntu-latest` although
your runner variables point at your runners.

**Cause.** GitHub passes no configuration variables to workflows triggered by pull requests from
forks, so the variables are empty and the template's fallback, `"ubuntu-latest"`, applies to both
jobs of the fork's own run.

**Fix.** This is often what you want. To send fork pull requests to your own runners, replace the
fallback in your copy of `cropshare.yml`, and use ephemeral runners for that group, since fork pull
requests run code from outside your organisation:

```yaml
      runs-on: ${{ vars.CROPSHARE_RUNS_ON || '{"group":"cropshare-forks"}' }}
```

The fix workflow is different: it runs from your default branch with your variables, so when it
re-runs a failed fork check, the hooks job of that re-run lands on your runners. So does the
[single-file template](workflows.md#cropshare-singleyml-one-file)'s `fork` job, which runs on
`pull_request_target` with your variables. See [Runners](runners.md#fork-pull-requests).

## "Workflow awaiting approval" after an autofix push

**Symptom.** After Cropshare pushes a fix commit, the pull request shows a **cropshare** run for the
new commit marked as awaiting approval, and the Actions tab lists it with the status
`action_required`. After a history rewrite there is one, for the new head; the record goes to a
hidden ref, not a branch, so it adds no run.

**Cause.** The fix was pushed with the workflow's `GITHUB_TOKEN`. GitHub does not run workflows for
such pushes; it records the `pull_request` run but holds it instead.

**Fix.** None needed; leave the run unapproved. The autofix job has already posted the
`cropshare/pre-commit` status on the fix commit: `success` if the hooks passed after the fix,
`failure` if some still fail. If you want a full check run on every fix commit instead, configure a
push token and set `retrigger: always`; see [Tokens and security](tokens-and-security.md#retriggering).

## `cropshare run` says no check run was found

**Symptom.** A `cropshare run` comment gets the reply "`cropshare run`: no check run found for
`<sha>`."

**Cause.** The head commit has no check run that can be re-run. The usual case is a fix commit
pushed with `GITHUB_TOKEN`: its only run is held as "action required", and held runs are skipped.
Another is a check workflow that does not call `cropshareci/hooks/.github/workflows/check.yml`
(for example one that runs `cropshare run` directly), or a `workflow` input in `cropshare-fix.yml`
naming the wrong file.

**Fix.** Comment `cropshare autofix` instead: it always runs a fresh check on the head commit and
posts `cropshare/pre-commit`. Check the `workflow` input if you set one. See
[Comment commands](comment-commands.md#cropshare-run).

## The check on a fork pull request does not push the fix

**Symptom.** On a pull request from a fork, the `cropshare / autofix` job of the check run
succeeds without pushing. Its summary says "Not pushed: a fork's own pull_request run cannot push to
the fork; fork fixes come from the cropshare fix workflow or the single-file template's fork job,
where installed".

**Cause.** In a fork's own `pull_request` run, GitHub gives the workflow a read-only token and no
secrets, so the check run cannot push. When the fork check concludes `failure`, the **cropshare
fix** workflow takes over: its `fork` job finds the open pull request for the fork's repository,
branch and commit, and its `fork autofix` job runs `check.yml` again for that commit from your
default branch, with write access and the push token.

With the [single-file template](workflows.md#cropshare-singleyml-one-file), the `fork` job of the
`pull_request_target` run does this instead, and the fork's `pull_request` run has only skipped
jobs. With the [private variant](workflows.md#cropshare-single-privateyml-private-and-internal-repositories),
fixes are not pushed to forks automatically; only a `cropshare autofix` comment does that.

**Fix.** None needed. Look for the **cropshare fix** run started by the completed check. If it
does not appear, see [Fork fixes, comment commands or autoupdate never run](#fork-fixes-comment-commands-or-autoupdate-never-run).
If it runs but does not push, see
[Autofix does not push to a fork pull request](#autofix-does-not-push-to-a-fork-pull-request).

## Status not posted in a fork's own run

**Symptom.** The `cropshare / autofix` job of a fork pull request's check run shows the warning
"could not post cropshare/pre-commit (the token is read-only, as for fork pull requests)".

**Cause.** Posting a commit status needs `statuses: write`, which fork `pull_request` runs never
get. The job treats the 403 or 404 response as a warning, not an error.

**Fix.** None needed. When the fork check completes, the **cropshare fix** workflow posts the
status: its `fork` job posts `success` for a passing check, and its `fork autofix` re-run posts
`failure` for a failing one. If the status never arrives, `cropshare-fix.yml` is missing from the
default branch, its `workflows:` line does not match the check workflow's name, or
`fork-autofix: false` is set; see
[Fork fixes, comment commands or autoupdate never run](#fork-fixes-comment-commands-or-autoupdate-never-run).

## Autofix does not push to a fork pull request

**Symptom.** The **cropshare fix** run for a fork pull request (job `fork autofix`) completes
without pushing, with one of these notices:

- `pushing to a fork needs a push token (CROPSHARE_PUSH_TOKEN)`
- `OWNER/REPO does not allow edits from maintainers, so fixes cannot be pushed`

**Cause.** `GITHUB_TOKEN` cannot write to forks, so pushes to forks need a GitHub App or personal
access token. Even with one, GitHub only lets maintainers push to a fork's branch when the pull
request has "Allow edits by maintainers" enabled.

**Fix.** Configure `CROPSHARE_APP_CLIENT_ID` and `CROPSHARE_APP_PRIVATE_KEY`, or
`CROPSHARE_PUSH_TOKEN`, as described in [Tokens and security](tokens-and-security.md), and ask the
contributor to enable "Allow edits by maintainers". Then comment `cropshare autofix`. Alternatively,
the contributor can run `pre-commit run --all-files` locally and push the result.

## The fork re-run fails with "Refusing to check out fork pull request code"

**Symptom.** The **cropshare fix** run for a fork pull request fails in the `pre-commit` job of
`fork autofix`, at "Check out the commit under test", with "Refusing to check out fork pull request
code from a 'workflow_run' workflow". The same can happen for `comment autofix` after a
`cropshare autofix` comment on a fork pull request.

**Cause.** `actions/checkout` refuses to check out fork code in `workflow_run` and
`pull_request_target` workflows unless `allow-unsafe-pr-checkout` is set. Workflows from before
v2.0.0 do not set it.

**Fix.** Use v2.0.0 or later (`@v2`, `@v2.0.0` or a later release) in both workflow files. From
v2.0.0 on, `check.yml` sets the option only for the fix workflow's re-runs, whose hooks job is
read-only, has no secrets and uses no hook cache; the trade-off is described in
[Fork code in fix-workflow re-runs](tokens-and-security.md#fork-code-in-fix-workflow-re-runs). To
avoid fork re-runs altogether, set `fork-autofix: false` in `cropshare-fix.yml`.

## The fix is too large to hand over

**Symptom.** The `cropshare / pre-commit` job warns "the fix is N bytes encoded, over the 900000
byte limit for job outputs; run pre-commit locally and push the result", and the autofix job's
summary says "The fix was too large to hand over between jobs; run pre-commit locally and push."
The status is posted as `failure`; nothing is pushed.

**Cause.** The hooks job hands the fix to the autofix job as a job output: a base64-encoded zip of
the patch and, for a [history rewrite](history-rewrite.md), the bundle of rewritten commits.
GitHub limits the size of job outputs, so Cropshare refuses fixes over 900,000 bytes encoded. Large
generated files, or a rewrite of many commits with large notebooks, can exceed it.

**Fix.** Apply the fix locally and push:

```bash
pre-commit run --all-files
git commit --all -m 'Apply pre-commit fixes'
git push
```

For a history rewrite, clean every commit yourself, for example with
`git rebase --exec 'pre-commit run --all-files || true; git commit --all --amend --no-edit' origin/main`,
then force-push.

## Autoupdate fails with "GitHub Actions is not permitted to create or approve pull requests"

**Symptom.** The `cropshare / autoupdate` job fails with a 403 error from `POST .../pulls`
containing "GitHub Actions is not permitted to create or approve pull requests". The branch
`cropshare-update-config` has been pushed, but no pull request exists.

**Cause.** Without a push token, the update pull request is opened with `GITHUB_TOKEN`, which needs
the setting "Allow GitHub Actions to create and approve pull requests".

**Fix.** Enable the setting under **Settings, Actions, General, Workflow permissions** for the
organisation and then for the repository (a repository cannot enable it while the organisation has
it off). Then run the **cropshare fix** workflow by hand to retry. Alternatively, configure a GitHub
App or `CROPSHARE_PUSH_TOKEN`, which is used for the pull request instead and also makes CI run on
it. See [Autoupdate](autoupdate.md#tokens-and-ci-on-the-update-pull-request).

## Push rejected for files under .github/workflows

**Symptom.** The autofix job fails at the push with a git error such as "refusing to allow a GitHub
App to create or update workflow `.github/workflows/...` without `workflows` permission".

**Cause.** The fix changes a workflow file (for example, `trailing-whitespace` on a workflow YAML).
Such pushes need a token with the Workflows permission, which `GITHUB_TOKEN` never has. With the
default `retrigger: never`, fixes to same-repository pull requests are pushed with `GITHUB_TOKEN`
even when a push token is configured; only fork pull requests and `retrigger: always` use the push
token.

**Fix.** Either fix those files locally and push, or configure a push token with the Workflows
permission (a GitHub App with Workflows: read and write, or a token with that permission) and set
`retrigger: always` in `cropshare.yml`, and in `cropshare-fix.yml` for `cropshare autofix`
comments:

```yaml
    with:
      retrigger: always
```

## Autofix stops with "not fixing again to avoid a loop"

**Symptom.** The autofix job ends without pushing and shows the notice "the head commit was made by
github-actions[bot]; not fixing again to avoid a loop" (or the App's bot name).

**Cause.** The head commit of the pull request is Cropshare's own fix commit, and the hooks still
change files on it. Hooks that keep changing their own output would otherwise produce an endless
series of fix commits. It only comes up when a check runs on the fix commit itself, for example
when the fix was pushed with a push token (`retrigger: always`, or any fork pull request), or when
someone approves the held run for a fix commit.

**Fix.** Look at the check run's hook output to see which hook keeps changing files, and fix its
configuration (two hooks that undo each other's changes are a common cause). To push the fix once
regardless, comment `cropshare autofix`, which skips this guard.

## Configuration validation errors

**Symptom.** The "Run hooks" step of the hooks job fails with the result "error" and an annotation
starting with `.pre-commit-config.yaml:`; the hooks do not run, and `cropshare/pre-commit` is
posted as `error`.

**Cause.** The file is missing, is not valid YAML, or fails pre-commit.ci's schema or Cropshare's
checks. Common cases: an unknown hook id in `skip`, an `autoupdate_schedule` other than `weekly`,
`monthly` or `quarterly`, or `autoupdate_branch: cropshare-update-config`.

**Fix.** Read the annotation: the last `=====>` line names the problem and the `==> At key:` lines
show where it is. Validate locally with `cropshare config` before pushing. See
[Configuration](configuration.md#validation) for every message.

## Installing hooks timed out

**Symptom.** The hooks job ends with the result "error" and the message "installing hooks timed out
after 900s". The step summary says no autofix will be attempted, and the status is `error`.

**Cause.** Installing the hook environments took longer than `install-timeout` (900 seconds by
default). This is most likely on a first run, when the Actions cache is empty, with hooks that
build large environments, or on runners with slow network access. A run that ends in an error does
not save the cache, so every retry starts from scratch.

**Fix.** Raise the timeout in your copy of `cropshare.yml`. Once a run passes or fails normally on a
pull request or push, the environments are cached and later installs are fast.

```yaml
jobs:
  cropshare:
    uses: cropshareci/hooks/.github/workflows/check.yml@v2
    with:
      install-timeout: 1800
```

Keep the template's other `with:` and `secrets:` lines. The hooks themselves have a separate limit,
`run-timeout` (also 900 seconds), which gives "pre-commit run timed out after 900s". See
[Workflows](workflows.md).

## git reports "dubious ownership"

**Symptom.** In a job that runs in a container, git fails with "detected dubious ownership in
repository".

**Cause.** The checkout belongs to the runner's user on the host, while the container runs as a
different user (usually root), and git refuses to work in repositories owned by someone else.

**Fix.** The check workflow already handles this: it sets git's `safe.directory` to `*` for the hook
run, and does the same inside the Docker sandbox. When the job runs as root in a container on a
persistent self-hosted runner, its last step also hands the workspace back to the runner's user. If
you see the error, it comes from your own workflow that runs `cropshare run` or `pre-commit`
directly; set the same variables there:

```yaml
    env:
      GIT_CONFIG_COUNT: '1'
      GIT_CONFIG_KEY_0: safe.directory
      GIT_CONFIG_VALUE_0: '*'
```

## Fork fixes, comment commands or autoupdate never run

**Symptom.** Checks run and same-repository pull requests are fixed, but no **cropshare fix** run
appears after a failed fork check, comment commands do nothing, or autoupdate never runs.

**Cause.** One of: `cropshare-fix.yml` is not on the default branch yet; the check workflow's
`name:` no longer matches the `workflows: [cropshare]` line of `cropshare-fix.yml` (only fork fixes
depend on it); `fork-autofix: false` is set in `cropshare-fix.yml` (fork fixes and fork statuses only); the allowed
actions policy blocks the reusable workflow (the run then fails at startup); or the fork's run is
waiting for approval as a first-time contributor's, so it has not concluded yet.

**Fix.** Merge `cropshare-fix.yml` to the default branch, keep its `workflows:` line equal to the
check workflow's `name:`, check the allowed actions policy, and approve waiting fork runs you trust.
See [Getting started](getting-started.md).

## The required check never passes on fix commits

**Symptom.** After an autofix push, branch protection keeps waiting for `cropshare / pre-commit` on
the fix commit.

**Cause.** The job was made the required check. Fix commits pushed with `GITHUB_TOKEN` get no job
run, only the `cropshare/pre-commit` status.

**Fix.** Require the status `cropshare/pre-commit` instead of the job.

## Autofix stops with "has moved past"

**Symptom.** The notice "pull request #N has moved past SHA" and no push.

**Cause.** New commits were pushed to the pull request after the check started. Cropshare only
pushes a fix for the commit that was checked.

**Fix.** None needed. The new commits get their own check run and, if needed, their own fix.

## No pull request comment after a history rewrite

**Symptom.** A history rewrite was pushed, but the pull request has no "Cropshare rewrote the
history of this pull request" comment.

**Cause.** The comment is posted by the `notice` job of the fix workflow, not by the check job.
With the [single-file template](workflows.md#cropshare-singleyml-one-file), that is its own
`notice` job, which runs after `check` or `fork` failed (after `check` alone in the private
variant). Either:

- the fix workflow is not installed, not on the default branch, or its `workflows:` line does not
  match the check workflow's `name:`, so it never runs after the check;
- the `notice` job ran and failed to post: it shows the warning "could not post the history
  rewrite notice: ...", for example when `pull-requests: write` is missing from the fix workflow's
  `permissions:`;
- there is no record to comment on: the autofix job shows the warning "could not record the fix
  archive under refs/cropshare/audit: ..." (its `GITHUB_TOKEN` lacks `contents: write`, or a git
  error), or `history_rewrite_notice: false` is set in `ci:`.

**Fix.** Install the [fix template](../templates/cropshare-fix.yml) as described in
[Getting started](getting-started.md), keep its `permissions:`, and read the warning in the
`notice` or `autofix` job. The next failed check or `cropshare autofix` comment on the pull request
posts any missing comment, once per record. The rewrite itself is unaffected either way; see
[History rewrite](history-rewrite.md#in-the-fix-workflow).

## Two runs for every pull request event

**Symptom.** With the single-file template, every push to a pull request starts two **cropshare**
runs. One of them finishes straight away with all its jobs skipped.

**Cause.** The template listens to both `pull_request` and `pull_request_target`, and GitHub starts
a run for each. Same-repository pull requests are handled by the `check` job in the
`pull_request` run, fork pull requests by the `fork` job in the `pull_request_target` run; every
job of the other run is skipped.

**Fix.** None needed: this is the trade-off of keeping everything in one file. The skipped run uses
no runner time. In a private or internal repository, use the
[private variant](getting-started.md#private-or-internal-repository),
`cropshare-single-private.yml`, which has no `pull_request_target` and starts one run per event.
Otherwise use the two-file setup. See [Workflows](workflows.md#cropshare-singleyml-one-file).

## Fixes pushed twice, or two sets of checks

**Symptom.** A pull request gets two fix commits for the same problem, two `cropshare/pre-commit`
updates from different runs, or both `cropshare / ...` and `check / ...` jobs.

**Cause.** Both setups are installed: the two-file templates (`cropshare.yml` and
`cropshare-fix.yml`) and the single-file template. Each acts on the same pull requests, comments and
schedules on its own.

**Fix.** Keep one setup. To keep the single file, delete the two-file workflows from the default
branch; to keep the two files, delete the single-file workflow. See [Getting started](getting-started.md#option-b-one-file).

## startup_failure on every pull request with the single-file template

**Symptom.** With the single-file template in a public repository, every pull request event
produces a **cropshare** run that ends in `startup_failure` with the annotation "GitHub restricts
`pull_request_target` on public repositories by default. To allow the event trigger, configure an
Actions policy." Fork pull requests get no check, no `cropshare/pre-commit` status and no fix.

**Cause.** GitHub blocks `pull_request_target` on public repositories by default
([default policy](https://gh.io/securely-using-pull_request_target#default-policy-for-pull_request_target)). The
template's `fork` job uses that event. Private and internal repositories are not affected.

**Fix.** Either:

- add an Actions policy that allows the event: Settings, Actions, Policies (repository
  administrators or organisation owners), New policy, enforcement **Active**, **Restrict events**.
  The list is an allowlist, so include `pull_request`, `pull_request_target`, `push`,
  `issue_comment`, `schedule` and `workflow_dispatch`, and `workflow_run` if the policy also covers
  repositories with the two-file setup. See GitHub's
  [control workflow execution](https://docs.github.com/en/actions/how-tos/administer/control-workflow-execution) guide; or
- switch to the two-file templates, which handle forks through `workflow_run` and are not affected
  (see [Getting started](getting-started.md#2-copy-the-two-templates)); or
- for a private or internal repository (for example one whose organisation policy restricts
  events), use the [private variant](getting-started.md#private-or-internal-repository),
  `cropshare-single-private.yml`, which does not use `pull_request_target` at all.

Removing `pull_request_target` from the single file does not help: a fork's `pull_request` run has a
read-only token and cannot post `cropshare/pre-commit`, so branch protection would block fork pull
requests.
