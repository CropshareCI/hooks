# Tokens and security

Cropshare hooks runs code chosen by pull requests (the hooks) and also pushes to pull request
branches. It keeps those two things in different jobs: the job that runs the code cannot write,
and the job that can write never runs the code.

## Trust model

| Job | Workflow and trigger | Runs repository code | Token | Secrets |
| --- | --- | --- | --- | --- |
| `pre-commit` | `check.yml`, from `pull_request`, `push`, `workflow_dispatch`, the fix workflow's re-runs, and the single-file template's `fork` job on `pull_request_target` | yes: hook code and hook installers from `.pre-commit-config.yaml` | `GITHUB_TOKEN` with `contents: read` | none |
| `autofix` | `check.yml`, same triggers | no | `GITHUB_TOKEN` with `contents: write`, `statuses: write`, `pull-requests: read`; optional push token | push token or App (empty in a fork's own run) |
| `fork` | `fix.yml`, from `workflow_run` | no | `GITHUB_TOKEN` with `pull-requests: read` | none used |
| `dispatch` | `fix.yml`, from `workflow_dispatch` with a pull request number (from the release after v2.2.0) | no | `GITHUB_TOKEN` with `pull-requests: read` | none used |
| `command` | `fix.yml`, from `issue_comment` | no | `GITHUB_TOKEN` with `actions: write`, `contents: read`, `issues: write`, `pull-requests: write` | none used |
| `notice` | `fix.yml`, from `workflow_run` after a failed pull request check, after a `cropshare autofix` comment re-run, or from the single-file template after its check failed (`notice-pr`) | no | `GITHUB_TOKEN` with `contents: read`, `pull-requests: write` | none used |
| `prune` | `fix.yml`, from `schedule` or `workflow_dispatch` | no | `GITHUB_TOKEN` with `contents: write`, `pull-requests: read` | none used |
| `autoupdate` | `fix.yml`, from `schedule` or `workflow_dispatch` | no (see below) | `GITHUB_TOKEN` with `contents: write`, `pull-requests: write`; optional push token | push token or App |

**The hooks job is untrusted.** The hooks are whatever the checked commit's
`.pre-commit-config.yaml` says. The job therefore gets a read-only token and references no
secrets. Its only way to influence the rest of the run is its job outputs: the result and the fix.
It saves the hook cache only on `pull_request` and `push` events, where GitHub scopes caches
written by pull request runs to that pull request, and the fix workflow's re-runs use no cache at
all.

**The autofix job is trusted.** It never checks out or runs repository code: it decodes the fix the
hooks job handed over, verifies it against the GitHub API and applies it with git in a temporary
clone. Every trusted git command runs with `core.hooksPath=/dev/null` (and commits with
`--no-verify`), so no git hooks run either. Tokens are passed to git as an
`http.<server>.extraheader` option, never in a URL, and are removed from error messages.

**The fix workflow is trusted.** `workflow_run`, `issue_comment`, `schedule` and
`workflow_dispatch` always run the workflow file from the default branch, so a pull request cannot
change it. Its `fork` and `command` jobs only read the event and the API. The fork and comment
re-runs call `check.yml` again, which keeps the same split: fork code runs only in the read-only
hooks job (see [Fork code in fix-workflow re-runs](#fork-code-in-fix-workflow-re-runs)).

**The single-file template** calls the same two reusable workflows, so the same jobs and the same
split apply. Its `fork` job uses `pull_request_target`; see
[`pull_request_target` in the single-file template](#pull_request_target-in-the-single-file-template).
The private variant, `cropshare-single-private.yml`, has no privileged pull request run at all: no
`pull_request_target` and no `workflow_run`, so fork code only runs in the fork's own read-only
`pull_request` run or after a `cropshare autofix` comment.

**Autoupdate** runs `pre-commit autoupdate` on the configuration of the base branch (trusted
content). It clones the hook repositories to read their tags and manifests but runs none of their
code. `autoupdate-sandbox: docker` isolates it further: your user id, all capabilities dropped,
`no-new-privileges`, `HOME=/tmp`. It keeps network access because it has to clone.

## The handed-over fix is hostile input

The fix travels from the hooks job to the autofix job as a job output: base64 of a zip archive,
at most 900,000 bytes encoded. Everything in it was produced by the untrusted job, so the autofix
job checks it before using any of it.

**Decoding and extraction**

| Check | Limit |
| --- | --- |
| Encoding | strict base64; anything else fails the job |
| Archive | must be a valid zip of at most 100 MB |
| Number of zip entries | at most 64 |
| Declared uncompressed size, and bytes actually written | at most 100 MB |
| Entry names | no NUL, no backslash, not absolute, no drive letter, no empty, `.` or `..` component |
| Entry types | regular files and directories only; symbolic links and special files are rejected |
| Destination | every path must resolve inside the extraction directory; files are created exclusively, never overwritten |

**`cropshare.json`** must be at most 64 KiB and match the schema exactly: `version` 1, `pr` an
integer from 0 to 2^31 - 1, `head_sha` a 40 or 64 hex digit commit id, `base_sha` empty or a commit
id, `clean_after_fix` a boolean, `rewrite` null or an object whose `base`, `old_head` and
`new_head` are commit ids, `commits` is 1 to 250, and `bundle` and `remaining_patch` are plain file
names (`[A-Za-z0-9_][A-Za-z0-9._-]{0,127}`) that exist in the archive. `cropshare.patch` must be
present. Anything else rejects the fix and fails the job (exit 1).

**Identity of the commit**

The commit that was checked is confirmed from independent sources before anything is pushed:

1. The expected commit comes from the workflow, not from the fix: the `head-sha` input of a
   re-run, else the pull request head of the event, else `github.sha`.
2. `cropshare.json` must name that commit, and its pull request number must match the run's when
   both are set.
3. The pull request read from the API must be open and its head must be that commit.
4. The branch and repository to push to come from the pull request in the API, and the branch
   name must be a valid ref name.
5. The commit fetched into the temporary clone must be that commit.
6. A plain fix is a normal, non-force push, so it fails if the branch moved meanwhile. A
   rewritten history is pushed with `--force-with-lease=refs/heads/<branch>:<original head>`, so
   it fails if the branch moved meanwhile. The [history rewrite record](#history-rewrite-record)
   goes to a hidden ref, never to the branch, so a failed or racing push cannot leave it there.

**Configuration** (`autofix_prs`, `autofix_commit_msg`, `history_rewrite`) is read through the
API from `.pre-commit-config.yaml` at the checked commit, never from the fix.

**Patches** are applied with `git apply --index`, which refuses paths inside `.git`. A history
rewrite is accepted only after the checks listed in
[history-rewrite.md](history-rewrite.md#in-the-autofix-job-trusted); a rewrite that fails them is
logged and replaced by a plain fix commit.

## Tokens

| Token | Where it comes from | Used for | Pushes start CI |
| --- | --- | --- | --- |
| `GITHUB_TOKEN` | `github.token` in each job | API calls, statuses, re-runs, reactions and comments, including the history rewrite notice; pushes to same-repository pull requests with `retrigger: never`; pushing and deleting history rewrite records under `refs/cropshare/audit` in the base repository | no |
| GitHub App installation token | `actions/create-github-app-token` from `CROPSHARE_APP_CLIENT_ID` and `CROPSHARE_APP_PRIVATE_KEY` | pushes to forks, retriggering pushes, autoupdate push and pull request | yes |
| Personal access token | `CROPSHARE_PUSH_TOKEN` | same as the App token, when no App is configured | yes |

Both templates pass the three secrets. When both an App and `CROPSHARE_PUSH_TOKEN` are configured,
the App token wins. Inside the jobs either one arrives as the environment variable
`CROPSHARE_PUSH_TOKEN`. In a fork's own `pull_request` run GitHub passes no secrets, so there is no
push token there.

### GitHub App (preferred)

1. Create a GitHub App (organisation or user settings, Developer settings, GitHub Apps). No
   webhook is needed.
2. Repository permissions:
   - **Contents**: read and write (push fixes and the update branch, delete the update branch);
   - **Pull requests**: read and write (open, update, close and comment on the autoupdate pull
     request);
   - **Workflows**: read and write, only if fixes or updates may touch files under
     `.github/workflows`.
3. Install it on the repositories that use Cropshare hooks.
4. Store its **client ID** as the secret `CROPSHARE_APP_CLIENT_ID` and a private key as
   `CROPSHARE_APP_PRIVATE_KEY`, on the repository or the organisation.

The workflows pass them to `actions/create-github-app-token` as `client-id` and `private-key`, and
pass the App slug to the commands, so fix and update commits are authored as `<app-slug>[bot]`.

### Personal access token

Store it as `CROPSHARE_PUSH_TOKEN`. A fine-grained token with Contents and Pull requests read and
write on the repositories works (add Workflows for workflow files). Commits are still authored as
`github-actions[bot]`; the token only authenticates the push and the pull request calls.

### Fixes that touch workflow files

Pushes that change files under `.github/workflows` need a token with the Workflows permission,
which `GITHUB_TOKEN` never has. With `retrigger: never`, same-repository fixes are pushed with
`GITHUB_TOKEN`, so if your hooks modify workflow files, set `retrigger: always` and configure a push
token or App with the Workflows permission.

## Retriggering

GitHub starts no workflow for a push made with the workflow's `GITHUB_TOKEN`. It still records a
`pull_request` run for such a push but holds it as "action required", so the pull request shows a
workflow awaiting approval. Leave it unapproved: the `cropshare/pre-commit` status already covers
the fix commit.

The `retrigger` input of `check.yml` (set it in `cropshare.yml`) decides which token pushes
same-repository fixes. The `retrigger` input of `fix.yml` does the same for `cropshare autofix`
comments. Fork re-runs always use `always`.

| Pull request | `retrigger` | Push token | Pushed with | New check run | Status on the fix commit |
| --- | --- | --- | --- | --- | --- |
| same repository | `never` (default) | any | `GITHUB_TOKEN` | no (held run) | posted by the autofix job: `success` if the hooks were clean after the fix, else `failure` |
| same repository | `always` | set | push token | yes | from the new check run |
| same repository | `always` | not set | `GITHUB_TOKEN` | no (held run) | posted by the autofix job, as for `never` |
| fork | any | set, and the fork allows maintainer edits | push token | yes, the fork's own run | `success` from the fix workflow's `fork` job when that run passes; otherwise another re-run |
| fork | any | not set, or edits not allowed | not pushed | | |

`retrigger: never` saves a full run per fix; the status it posts comes from the second hook run the
hooks job did on the fixed tree. Use `always` if other workflows must also run on the fix commit:

```yaml
jobs:
  cropshare:
    uses: cropshareci/hooks/.github/workflows/check.yml@v2
    with:
      retrigger: always
```

Keep the template's other `with:` and `secrets:` lines.

## Required check

Require the commit status **`cropshare/pre-commit`** in branch protection or a ruleset, not the
`cropshare / pre-commit` check run. With `retrigger: never` the fix commit has no check run, only
the status.

The autofix job posts the status for every hook run that reports a result, including pushes to the
default branch and `workflow_dispatch` runs: `success` for passed, `failure` for failed, `error`
when the hooks could not run, including a missing or invalid configuration. No status is posted
when the run is cancelled (for example superseded by a newer push) or when the hooks job fails
before the hook run, for example at checkout.

Fork pull requests: a fork's own run cannot post statuses, so the fix workflow posts them. After a
passing fork check its `fork` job posts `success` on the fork's head commit; after a failing one
the `fork autofix` re-run posts `failure` and pushes the fix. With `fork-autofix: false`, fork pull
requests get no `cropshare/pre-commit` status.

## Fork pull requests

| Step | Where | What happens |
| --- | --- | --- |
| 1 | The fork's own `pull_request` run | Read-only token, no secrets, no configuration variables. The hooks job runs as usual. The autofix job cannot post the status (a warning) and declines to push with "a fork's own pull_request run cannot push to the fork; fork fixes come from the cropshare fix workflow or the single-file template's fork job, where installed". |
| 2 | Fix workflow, job `fork` | Starts when the fork check concludes `success` or `failure`. After `success`, `cropshare fork` posts `cropshare/pre-commit` `success` on the fork's head commit and stops. After `failure`, it finds the open pull request whose head repository, branch and commit match the run. |
| 3 | Fix workflow, job `fork autofix` | Only after `failure`. Calls `check.yml` again for that commit with `pr`, `head-sha`, `base-sha` and `retrigger: always`. Its hooks job is read-only, references no secrets and uses no hook cache. Its autofix job posts `cropshare/pre-commit` on the fork's commit and pushes the fix to the fork with the push token. |

- `GITHUB_TOKEN` cannot write to forks, so pushing a fix to a fork needs a push token. Without one
  the autofix job declines with "pushing to a fork needs a push token (CROPSHARE_PUSH_TOKEN)".
- The pull request must have "Allow edits by maintainers" enabled (`maintainer_can_modify`).
  GitHub offers that option only on forks owned by a user account, not by an organisation.
- If the fork was deleted, or the head branch name is invalid, nothing is pushed.
- The push is made with the push token, so it starts the fork's own check run again; when that
  passes, step 2 posts `success` on the fix commit.
- With the [single-file template](workflows.md#cropshare-singleyml-one-file), steps 1 to 3 are
  one `pull_request_target` run: its `fork` job checks the fork's commit and pushes the fix, with
  the same isolation as step 3. The fix workflow's `fork` job is not used, so after a passing
  check the status comes from that run's `autofix` job. With the variable `CROPSHARE_FORK_AUTOFIX`
  set to `false`, the run passes `push-fixes: false`: fork pull requests are still checked and get
  the status, but nothing is pushed. The fork's code still runs (read-only) in that
  `pull_request_target` run; to avoid such runs entirely, use the two-file setup with
  `fork-autofix: false`.
- Set `fork-autofix: false` in `cropshare-fix.yml` to turn steps 2 and 3 off. Fork pull requests
  then only get their own check run, and no `cropshare/pre-commit` status.

### Fork code in fix-workflow re-runs

Checking out a fork's code in a `workflow_run` workflow is the pattern GitHub warns about, because
such workflows run in the context of your default branch. `actions/checkout` refuses it unless
`allow-unsafe-pr-checkout` is set. `check.yml` sets that option only when a caller passes
`head-sha`, which only the fix workflow's re-runs do (`fork autofix`; `comment autofix` for a
`cropshare autofix` comment, and `manual autofix` for a run started by hand, on a fork pull
request), and the single-file template's `fork` job,
which runs on `pull_request_target` in the same context.

What limits the exposure:

- The job that runs the fork's code has `contents: read`, references no secrets, and neither
  restores nor saves the hook cache, so it never sees your default branch's cache entries.
  Installs take longer as a result.
- The secrets and the write token are used only by the separate autofix job, which never runs the
  code and treats its output as [hostile input](#the-handed-over-fix-is-hostile-input). That job
  can run on a different runner group.
- The fork's code is the same code that already ran in the fork's own check run.

What remains:

- The re-run uses your repository's read-only token rather than the fork run's. On a public
  repository it grants nothing beyond what is public.
- Hook code shares its job with the steps that run after it. On the default image it runs in the
  same container as those steps, so a hook could leave a process behind to interfere with them,
  including action steps that receive the job's Actions runtime credentials. The Docker sandbox
  keeps hook processes in separate containers.
- The re-run lands on the runners your variables select, which may be your own (see
  [runners.md](runners.md#fork-pull-requests)).

Recommendations for repositories that accept fork pull requests:

- Use ephemeral runners for the hooks job, so nothing a hook leaves behind reaches another job.
- Keep the trusted jobs on a separate runner group with `CROPSHARE_FIX_RUNNER_GROUP`, so a runner
  that ran fork code never holds the push token.
- Run hooks in the Docker sandbox (`check-image: ''` and `sandbox: docker` in `cropshare-fix.yml`),
  which keeps hook processes in separate, network-less containers.
- If none of this fits, set `fork-autofix: false` and let contributors apply fixes themselves.

## History rewrite record

After an accepted [history rewrite](history-rewrite.md), and unless
`history_rewrite_notice: false` is set:

| Step | Job and token | Permission | What it writes |
| --- | --- | --- | --- |
| Record | `autofix` job of the check run (or of the fix workflow's re-run), `GITHUB_TOKEN` | `contents: write`, already in the check template | a parentless commit holding only `.cropshare/autofix-<sha12>.zip`, the exact fix archive, force-pushed to the hidden ref `refs/cropshare/audit/pr-<N>/<original head sha>` |
| Notice | `notice` job of the fix workflow, `GITHUB_TOKEN` | `pull-requests: write`, already in the fix template | one pull request comment per record, marked with `<!-- cropshare-rewrite-record <sha> -->` |
| Expiry | `prune records` job of the fix workflow, weekly and on `workflow_dispatch`, `GITHUB_TOKEN` | `contents: write` and `pull-requests: read` | deletes records of pull requests closed for at least `history_rewrite_record_days` (default 30) or gone |

The record and the notice are best effort: a failure is logged as a warning and the rewrite goes
ahead.

**What the record contains.** The record has no parent, so it does not keep the original commits
reachable. But the archive's `cropshare.patch` is a diff against the original head, so for a
notebook rewrite it contains the removed outputs as deleted lines. Until the record expires or is
deleted, it holds what the rewrite removed.

**Who can read it.** The hidden ref lives in the base repository, also for fork pull requests.
Anyone with read access to the repository can list it with `git ls-remote`, fetch it, or open the
record commit's URL; for a public repository, that is everyone. It is not shown as a branch.

**How long it stays.** Records of open pull requests are kept. After a pull request is closed or
merged, the `prune records` job deletes its records once `history_rewrite_record_days` have passed,
on its next scheduled run; with `0`, on the first run after closing. Anyone with write access can
delete one earlier (`git push origin --delete refs/cropshare/audit/pr-<N>/<sha>`). Without the fix
workflow, nothing deletes them. GitHub may keep the objects for a while after the ref is deleted.

**What the rewrite does not do.** It cleans the branch history; it does not erase data from GitHub.
The original commits were on GitHub before the hooks ran and stay reachable by sha until GitHub
removes unreachable objects. Treat anything sensitive that was pushed in a pull request as leaked.

## `pull_request_target` in the single-file template

**GitHub's default policy.** GitHub blocks `pull_request_target` on public repositories by default
([default policy](https://gh.io/securely-using-pull_request_target#default-policy-for-pull_request_target)).
The run fails at startup with "GitHub restricts `pull_request_target` on public repositories by
default". Private and internal repositories are not affected. A public repository that wants the
single-file template needs an Actions policy that allows the event (see [Getting
started](getting-started.md#option-b-one-file)); otherwise use the two-file templates, which handle
forks through `workflow_run` and never use `pull_request_target`.

**Why Cropshare uses it only for the isolated fork job.** A fork's own `pull_request` run has a
read-only token and no secrets, so it can neither post `cropshare/pre-commit` nor push a fix. One of
the two privileged triggers is needed: the two-file setup uses `workflow_run`, the single file uses
`pull_request_target`. The single file confines it to the `fork` job, whose code-running part is
isolated as below; same-repository pull requests use the plain `pull_request` run.

The [single-file template](workflows.md#cropshare-singleyml-one-file) fixes fork pull requests from
a `pull_request_target` run. Security scanners flag `pull_request_target`, because such a run has
the base repository's secrets and a write token, and checking out the pull request's code in it is
a well-known way to leak them. Here the run is split the same way as the fix workflow's fork
re-run:

- **The workflow file comes from the default branch.** GitHub always runs `pull_request_target`
  from the base branch's copy, so a fork cannot change the jobs, their permissions or what they do
  with secrets.
- **No pull request code runs in a job with secrets or a write token.** The `fork` job calls
  `check.yml` with `head-sha`, which is the only case in which the `pre-commit` job checks out the
  fork's commit (with `allow-unsafe-pr-checkout`). That job has `contents: read`, references no
  secrets, and neither restores nor saves the hook cache.
- **The job that holds the push token never runs the code.** The `autofix` job only decodes and
  verifies the fix as [hostile input](#the-handed-over-fix-is-hostile-input) and pushes it.
- **The same limits as before.** The fork's code is the code a `pull_request` run would have run;
  the remaining exposure is the one described under
  [Fork code in fix-workflow re-runs](#fork-code-in-fix-workflow-re-runs), and the same
  recommendations apply.

The `check` and `fix` jobs of the template never run on `pull_request_target`, and the `fork` job
never runs for same-repository pull requests. The `notice` job does run there after a failed
`fork` job, but it only calls `fix.yml`'s `notice` job, which reads the API and the record refs and
never checks out pull request code. Unlike a fork's `pull_request` run, a
`pull_request_target` run receives your configuration variables, so the hooks job lands on the
runners they select (see [Runners](runners.md#fork-pull-requests)).

## Loop guard

Before applying a fix, the autofix job compares the author email of the pull request's head commit
with the bot's: `41898282+github-actions[bot]@users.noreply.github.com`, or
`<app user id>+<app-slug>[bot]@users.noreply.github.com` with an App. If they match it stops, so a
fix that does not settle (a hook that keeps changing its own output) cannot push commit after
commit when each push starts a new check. A `cropshare autofix` comment applies the fix anyway,
since it runs with `force`.

## Concurrency

| Scope | Behaviour |
| --- | --- |
| Check runs | The template's group `cropshare-<pull request number or ref>` with `cancel-in-progress: true`: a newer push cancels the older run, its autofix job included. |
| Fix workflow re-runs | No group. They can overlap with a check run for the same pull request. |
| `autoupdate` | `cropshare-autoupdate`, queued, never cancelled. |

Overlapping jobs cannot push over each other: every push is guarded by the expected head commit,
the plain fix push is not forced, and the rewrite push uses `--force-with-lease`. The loser fails
with a git error or stops with "has moved past".

## The read-only token in the hooks job

The hooks job's `actions/checkout` keeps its default `persist-credentials: true`, which stores the
job's `GITHUB_TOKEN` in the checkout's git configuration, where hook code can read it. It is kept
because the job itself fetches from `origin` after checkout: a history rewrite and
`changed_files_only: true` deepen the shallow clone to the merge base, and `submodules: true` clones
submodules, all of which need credentials on private repositories.

The token has `contents: read` only and stops working when the job ends. On a public repository it
grants nothing beyond what is already public. With `sandbox: docker` the install phase never sees
the checkout (it runs in a scratch directory holding only the configuration), and the run phase
has no network to send the token anywhere.

## Self-hosted runners

A pull request, including one from a fork, runs its hooks on whichever runner the hooks job lands
on. For repositories that accept outside contributions:

- **Use ephemeral runners** (one job per runner, fresh each time) for the hooks job, so nothing a
  hook leaves behind reaches the next job.
- **Keep the trusted jobs on a separate runner group** through `CROPSHARE_FIX_RUNNER_GROUP` (see
  [runners.md](runners.md#organisation-and-repository-variables)), so a runner that ran pull
  request code never holds write tokens and secrets.
- **Use `sandbox: docker`** with `image: ''` to run hooks without network access, as your user,
  with all capabilities dropped (see [runners.md](runners.md#docker-sandbox)).
- **Require approval for workflows from outside contributors** in the repository or organisation
  Actions settings.

## Supply chain

- Every third-party action used by the workflows (`actions/checkout`, `actions/cache/restore`,
  `actions/cache/save`, `actions/create-github-app-token`, and `actions/setup-python` in the
  project's own tests) is pinned to a full commit SHA. [Dependabot](../.github/dependabot.yml)
  checks `/` and `/actions/setup` weekly and groups the updates, and also keeps the `uv.lock`
  dependencies current.
- Releases are immutable: once `v2.0.0` is published, its tag cannot be moved or deleted.
- Release commits reference the setup action and, in `fix.yml`, `check.yml` at their own release
  tag, so pinning a workflow to `@v2.0.0` or to the release commit SHA pins the Python code too
  (see [workflows.md](workflows.md#versioning)).
- Python dependencies installed by the setup action (`cfgv`, `pyyaml`, `pre-commit-ci-config`, and
  `pre-commit` when the environment lacks it) are resolved from PyPI at install time.
