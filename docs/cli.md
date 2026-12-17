# `cropshare` command line reference

The workflows install the `cropshare` Python package (console script `cropshare`) with the
[setup action](workflows.md#the-setup-action) and call one subcommand per job. Every subcommand
can also be run by hand.

```text
cropshare {config,run,autofix,autoupdate,fork,pull-request,notice,prune,command} [options]
cropshare <subcommand> --help
```

| Subcommand | Trust | Called by |
| --- | --- | --- |
| [`config`](#cropshare-config) | either | not called by the workflows; a helper for local use and other CI |
| [`run`](#cropshare-run) | untrusted: executes hook code | `check.yml`, job `pre-commit`, step "Run hooks" |
| [`autofix`](#cropshare-autofix) | trusted: never executes repository code | `check.yml`, job `autofix` |
| [`fork`](#cropshare-fork) | trusted | `fix.yml`, job `fork` |
| [`pull-request`](#cropshare-pull-request) | trusted | `fix.yml`, job `dispatch` (`manual pull request`) |
| [`notice`](#cropshare-notice) | trusted | `fix.yml`, job `notice` |
| [`prune`](#cropshare-prune) | trusted | `fix.yml`, job `prune records` |
| [`command`](#cropshare-command) | trusted | `fix.yml`, job `command` |
| [`autoupdate`](#cropshare-autoupdate) | trusted | `fix.yml`, job `autoupdate` |

Usage errors (an unknown option, a missing `--expected-sha`, a value outside `choices`) exit with
argparse's status 2.

## Common behaviour

### Environment variables

| Variable | Read by | Meaning |
| --- | --- | --- |
| `CROPSHARE_TOKEN` | `autofix`, `fork`, `pull-request`, `notice`, `prune`, `command`, `autoupdate` | API token. Wins over `GITHUB_TOKEN` when both are set. |
| `GITHUB_TOKEN` | `autofix`, `fork`, `pull-request`, `notice`, `prune`, `command`, `autoupdate` | API token when `CROPSHARE_TOKEN` is unset. In the workflows this is `github.token`; pushes made with it start no new workflow runs. |
| `CROPSHARE_PUSH_TOKEN` | `autofix` (name changeable with `--push-token-env`), `autoupdate` (fixed name) | Optional GitHub App installation token or PAT used to push to forks, to retrigger CI, and for autoupdate pull requests. |
| `CROPSHARE_FIX` | `autofix` (name changeable with `--fix-env`) | The fix handed over by `cropshare run`: its `fix` output. |
| `CROPSHARE_FIX_TOO_LARGE` | `autofix` | `true` when `cropshare run` left the fix out because it was too large; only changes the message. |
| `GITHUB_REPOSITORY` | `autofix`, `fork`, `pull-request`, `notice`, `prune`, `command`, `autoupdate` | `owner/repo` the command acts on. `autoupdate` exits 1 without it. |
| `GITHUB_API_URL` | `autofix`, `fork`, `pull-request`, `notice`, `prune`, `command`, `autoupdate` | Default `https://api.github.com`. |
| `GITHUB_SERVER_URL` | `autofix`, `fork`, `pull-request`, `notice`, `prune`, `command`, `autoupdate` | Default `https://github.com`. Used for clone and push URLs, run links, record links and compare links. |
| `GITHUB_EVENT_NAME` | `autofix`, `fork`, `command`, `autoupdate` | `autofix` never pushes to forks during `pull_request`; `fork` acts only on `workflow_run`; `command` acts only on `issue_comment`; `autoupdate` treats `workflow_dispatch` as `--force`. |
| `GITHUB_EVENT_PATH` | `fork`, `notice`, `command` | The event payload: the `workflow_run` object, or the comment and issue. `notice` reads it only without `--pr`. |
| `GITHUB_RUN_ID` | `autofix` | Builds the status link to the current run when `--run-url` is empty. |
| `GITHUB_OUTPUT` | all | Step outputs are appended here. Unset means outputs are dropped. |
| `GITHUB_STEP_SUMMARY` | `run`, `autofix`, `fork`, `pull-request`, `notice`, `prune`, `command`, `autoupdate` | The Markdown summary is appended here. Unset means no summary. |
| `PRE_COMMIT_HOME` | `run` | Hook environment cache. Default `~/.cache/cropshare/pre-commit`. |

Messages for the Actions log are printed as workflow commands (`::error::`, `::warning::`,
`::notice::`, `::group::`). Outside Actions they are plain lines on standard output.

### Step outputs

| Subcommand | Outputs |
| --- | --- |
| `config` | `autofix_prs`, `autofix_commit_msg`, `autoupdate_branch`, `autoupdate_commit_msg`, `autoupdate_schedule`, `skip`, `submodules`, `history_rewrite` |
| `run` | `result`, `fixable`, `rewrite`, `fix`, `fix_too_large` |
| `autofix` | `pushed`, `sha`, `rewritten` |
| `fork` | `pr`, `head_sha`, `base_sha` |
| `pull-request` | `pr`, `head_sha`, `base_sha` |
| `notice` | `posted` |
| `prune` | `deleted` |
| `command` | `command`, and for `autofix` also `pr`, `head_sha`, `base_sha` |
| `autoupdate` | `updated`, `pr` |

Booleans are written as `true` or `false`. Multi-line values use the heredoc form with a random
delimiter.

## `cropshare config`

Validates `.pre-commit-config.yaml` with the upstream pre-commit.ci schema (`pre-commit-ci-config`)
plus the Cropshare `history_rewrite`, `history_rewrite_notice`, `history_rewrite_record_days`,
`changed_files_only` and `autoupdate` keys, and exports the resolved `ci:` settings below as step
outputs (the last four are validated but not exported). The workflows do not call it:
`cropshare run` performs the same validation and reports a bad configuration as `result=error`.
Use it to validate before pushing, or as a step in another CI system.

| Flag | Default | Meaning |
| --- | --- | --- |
| `--path` | `.pre-commit-config.yaml` | Configuration file to validate. |

| Output | Value |
| --- | --- |
| `autofix_prs` | `true` or `false` |
| `autofix_commit_msg` | the message, with the Cropshare default when the key is absent |
| `autoupdate_branch` | the branch, or empty |
| `autoupdate_commit_msg` | the message, with the Cropshare default when the key is absent |
| `autoupdate_schedule` | `weekly`, `monthly` or `quarterly` |
| `skip` | hook ids joined with `,` |
| `submodules` | `true` or `false` |
| `history_rewrite` | patterns joined with `,` |

Prints `<path>: ok` and exits 0 when valid. On a missing file, invalid YAML, a schema error, a
reserved `autoupdate_branch`, a malformed `history_rewrite`, a `history_rewrite_notice` or
`changed_files_only` or `autoupdate` that is not a boolean, or a `history_rewrite_record_days`
that is not a whole number of 0 or more, it prints an `::error::` line and exits 1. The keys
themselves are described in [configuration.md](configuration.md).

## `cropshare run`

Installs and runs the hooks in the current directory, which must be a git checkout (it may be
shallow). It needs no GitHub environment: everything comes from the flags and the working
directory.

| Flag | Default | Meaning |
| --- | --- | --- |
| `--sandbox` | `none` | `none` runs `pre-commit` directly; `docker` runs it in containers (see [Docker sandbox](runners.md#docker-sandbox)). |
| `--image` | `ghcr.io/pre-commit-ci/runner-image:latest-full` | Image for `--sandbox docker`. Ignored otherwise. |
| `--docker` | `docker` | Container CLI executable for `--sandbox docker`. |
| `--artifact-dir` | `''` | Directory to write the fix files to. Empty writes nothing, never attempts a history rewrite and leaves the `fix` output empty. A relative path is resolved against the checkout. The name is kept from v1; nothing is uploaded. |
| `--pr` | `0` | Pull request number recorded in `cropshare.json`. History rewrite is only attempted when it is non-zero. |
| `--base-sha` | `''` | Pull request base commit, or for a push the commit before it. Required for a history rewrite, and the starting point for `ci.changed_files_only`. An empty or all-zero sha means no base. |
| `--install-timeout` | `900` | Seconds for `pre-commit install-hooks`. `0` or less means no limit. |
| `--run-timeout` | `900` | Seconds for each `pre-commit run`. `0` or less means no limit. |

What it does:

1. Loads `.pre-commit-config.yaml`. Errors give `result=error`.
2. Records `HEAD`. If `ci.submodules` is true, runs `git submodule update --init --recursive`.
3. Runs `pre-commit install-hooks`.
4. Runs `pre-commit run --all-files --show-diff-on-failure --color=always` with `SKIP` set to
   `ci.skip` (any `SKIP` already in the environment is replaced) and `PRE_COMMIT_COLOR=always`.
   Without a sandbox, `pre-commit` comes from `PATH`, falling back to `python -m pre_commit`. When
   `ci.changed_files_only` is true, it finds the merge base of `--base-sha` and `HEAD` (deepening a
   shallow clone from `origin`) and runs `--from-ref <merge base> --to-ref HEAD` instead of
   `--all-files`; with no usable `--base-sha` or no merge base it prints a notice or warning and
   checks all files.
5. If tracked files now differ from `HEAD`, saves `git diff --binary HEAD` and runs the hooks a
   second time to learn whether everything passes once the fixes are applied.
6. With `--artifact-dir`, writes the fix files and, when the conditions hold, the history
   rewrite (see [architecture.md](architecture.md#history-rewrite-hooks-job)).
7. Writes the step summary and outputs. The fix files are zipped and base64-encoded into the `fix`
   output, unless the encoded form exceeds 900,000 bytes, in which case it warns and sets
   `fix_too_large` instead.

| Output | Values |
| --- | --- |
| `result` | `passed` (every hook passed, nothing changed), `failed` (a hook failed or modified files), `error` (configuration, git or submodule failure, install failure or timeout, run timeout) |
| `fixable` | `true` when the hooks modified tracked files, even without `--artifact-dir` |
| `rewrite` | `true` when a history rewrite was produced |
| `fix` | base64 of a zip of the files in `--artifact-dir`, or empty |
| `fix_too_large` | `true` when the encoded fix exceeded 900,000 bytes |

Files written to `--artifact-dir` when `fixable` is true:

| File | When |
| --- | --- |
| `cropshare.json` | always |
| `cropshare.patch` | always |
| `cropshare-rewrite.bundle` | history rewrite produced |
| `cropshare-remaining.patch` | history rewrite produced and fixes remain outside the rewritten files |

The format is in [architecture.md](architecture.md#the-fix-hand-over). A failed rewrite prints a
warning and falls back to the plain patch.

Exit status: 0 when `result` is `passed`, 1 otherwise.

### Running `cropshare run` locally or outside GitHub

`cropshare run` works from a plain checkout with no `GITHUB_*` variables, which is how it can be
driven by other CI systems.

```sh
python3 -m venv ~/.local/share/cropshare-venv
~/.local/share/cropshare-venv/bin/pip install 'cropshare[hooks] @ git+https://github.com/cropshareci/hooks@v2.0.0'
cd path/to/your/repository
~/.local/share/cropshare-venv/bin/cropshare run
```

Drop `[hooks]` if `pre-commit` is already on your `PATH`.

Things to know:

- Like `pre-commit run --all-files`, it modifies files in place.
- It compares the working tree with `HEAD`, so uncommitted changes to tracked files count as hook
  fixes. Run it on a clean checkout.
- The cache defaults to `~/.cache/cropshare/pre-commit`, separate from pre-commit's own. Set
  `PRE_COMMIT_HOME=~/.cache/pre-commit` to share environments with your local pre-commit.
- To see the fix files the hooks job would hand over, pass a directory outside the checkout:
  `cropshare run --artifact-dir /tmp/cropshare-fix`.
- With `changed_files_only: true`, pass `--base-sha "$(git merge-base origin/main HEAD)"` to
  check only your changes; without it, all files are checked.
- To try a history rewrite, also pass `--pr 1 --base-sha "$(git merge-base origin/main HEAD)"`.
  The rewrite fetches missing history from the remote named `origin`, works in a temporary
  worktree under `.git/cropshare-rewrite`, and never moves your branches; the result is only in
  the bundle.
- `--sandbox docker` needs a Docker daemon your user can reach.

## `cropshare autofix`

Trusted. Posts the `cropshare/pre-commit` status for the checked commit and, for pull requests,
verifies and pushes the fix handed over by `cropshare run`.

| Flag | Default | Meaning |
| --- | --- | --- |
| `--expected-sha` | required | The commit the hooks ran on. The status is posted here, and the fix must have been made for it. |
| `--pr` | `0` | Pull request number. `0` means the run is not for a pull request: the status is posted, nothing is pushed. |
| `--result` | `''` | The `result` output of `cropshare run`. `passed`, `failed` and `error` post `success`, `failure` and `error`; anything else posts no status. |
| `--force` | off | Apply even when `autofix_prs` is false, and skip the loop guard. |
| `--fix-env` | `CROPSHARE_FIX` | Name of the environment variable holding the fix. Empty means no fix. |
| `--app-slug` | `''` | GitHub App slug. Commits are authored as `<app-slug>[bot]`; empty means `github-actions[bot]`. |
| `--push-token-env` | `CROPSHARE_PUSH_TOKEN` | Name of the environment variable holding the push token. Empty means no push token. |
| `--retrigger` | `never` | `never` or `always`. See [Retriggering](tokens-and-security.md#retriggering). |
| `--report-only` | off | Post the status and stop: nothing is read from `--fix-env` and nothing is pushed. Set by `check.yml` when its `push-fixes` input is `false`. |
| `--run-url` | `''` | Link for the statuses. Empty uses the current run, from `GITHUB_SERVER_URL`, `GITHUB_REPOSITORY` and `GITHUB_RUN_ID`. |

Behaviour:

1. Posts `cropshare/pre-commit` on `--expected-sha` according to `--result` ("pre-commit hooks
   passed", "pre-commit hooks failed", "pre-commit hooks could not run"). A 403 or 404 response,
   as with the read-only token of a fork pull request run, is a warning, not an error.
2. With `--report-only`, reports "Pushing fixes is turned off for this run; only the status was
   posted.", sets `pushed` to `false` and exits 0.
3. Reads the fix from the `--fix-env` variable. Without one it reports "Nothing to fix." (or, when
   `CROPSHARE_FIX_TOO_LARGE` is `true`, that the fix was too large to hand over) and exits 0.
4. With `--pr 0`, reports "Fixes are only pushed to pull requests." and exits 0.
5. Decodes and checks the fix as described in
   [tokens-and-security.md](tokens-and-security.md#the-handed-over-fix-is-hostile-input), then
   applies it as described in [architecture.md](architecture.md#autofix-job). During a
   `pull_request` event it never pushes to a fork; it declines with "a fork's own pull_request run
   cannot push to the fork; fork fixes come from the cropshare fix workflow or the single-file
   template's fork job, where installed".
6. After pushing with `GITHUB_TOKEN`, posts `cropshare/pre-commit` on the new head: `success`
   ("pre-commit hooks pass after autofix") when the hooks were clean after the fix, else `failure`
   ("pre-commit hooks still fail after autofix"). After a push that retriggers CI it posts nothing.

Declining to push (pull request closed or moved, fix made for another commit or pull request,
invalid configuration at the head, `autofix_prs: false`, deleted head repository, fork without
maintainer edits or push token, invalid branch name, loop guard, empty patch) prints a notice and
exits 0.

| Output | Value |
| --- | --- |
| `pushed` | `true` when a commit was pushed |
| `sha` | the new head commit, or empty |
| `rewritten` | `true` when the pull request history was rewritten |

The step summary lists the status posted and what was pushed. Exit status: 0 when it pushed,
declined or had nothing to do; 1 on API or git errors, an invalid or hostile fix, an invalid
`--expected-sha`, or a patch that does not apply.

## `cropshare fork`

Trusted. Handles a completed fork check: posts the status for a passing one, and finds the open
pull request for a failing one so the fix workflow can re-run the check with write access. It
takes no flags.

1. Sets `pr`, `head_sha` and `base_sha` to empty.
2. Acts only on a `workflow_run` event for a `pull_request` run whose head repository is not this
   repository. Otherwise it prints a notice ("not a completed pull request check" or
   "same-repository pull requests are fixed inside the check run") and exits 0.
3. Conclusion `success`: posts `cropshare/pre-commit` `success` ("pre-commit hooks passed") on the
   run's head commit, linking the fork's run, prints a notice and exits 0 without setting outputs,
   so no re-run starts. Needs `statuses: write`.
4. Any conclusion other than `success` or `failure`: prints "the fork check concluded ...; nothing
   to fix" and exits 0.
5. Conclusion `failure`: lists open pull requests with head `<fork owner>:<head branch>` and picks the one whose head
   commit and head repository match the run. Without one, it prints "no open pull request from
   `<repo>` at `<sha>`" and exits 0. Otherwise sets `pr`, `head_sha` and `base_sha` from that pull
   request and writes a summary.

| Output | Value |
| --- | --- |
| `pr` | the pull request number, or empty |
| `head_sha` | its head commit, or empty |
| `base_sha` | its base commit, or empty |

API errors fail the command.

## `cropshare pull-request`

Trusted, from the release after v2.2.0. Resolves an open pull request for a manually started
autofix, so the fix workflow can re-run the check for it with autofix forced (see
[workflows.md](workflows.md#jobs-1), jobs `dispatch` and `dispatch-autofix`).

| Flag | Default | Meaning |
| --- | --- | --- |
| `--pr` | `0` | The pull request number. |

1. Sets `pr`, `head_sha` and `base_sha` to empty.
2. Fails (exit 1, error annotation) when `--pr` is not a positive number ("--pr must be a pull
   request number"), when the API call fails, or when the pull request is not open ("pull request
   #N is not open").
3. Otherwise sets `pr`, `head_sha` and `base_sha` from the pull request, as the `command` job does
   for a `cropshare autofix` comment, and writes a summary.

It checks no author or permission: starting a workflow by hand already needs write access to the
repository.

## `cropshare notice`

Trusted. Comments on a pull request about its
[history rewrite](history-rewrite.md#in-the-fix-workflow) records.

| Flag | Default | Meaning |
| --- | --- | --- |
| `--pr` | `0` | Pull request number. `0` takes the first pull request of the `workflow_run` event. |

1. Without a pull request number, prints the notice "no pull request to comment on" and exits 0.
2. Lists the records of that pull request with `git ls-remote` of
   `refs/cropshare/audit/pr-<N>/*` in the repository. Without records it posts nothing.
3. Reads the pull request's comments, and reads `history_rewrite_record_days` from the default
   branch's configuration (30 when it is missing or invalid).
4. For each record whose marker `<!-- cropshare-rewrite-record <record sha> -->` is not in a comment
   yet, fetches the record commit to read its `Cropshare-*` trailers and posts a pull request
   comment: the marker, the heads before and after, the number of rewritten commits, links to the
   record commit and to the archive blob, the ref, how long the record is kept, the commands to
   reset a local checkout, and that the rewrite does not erase data from GitHub. Needs
   `pull-requests: write`.
5. Sets `posted` to the number of comments posted and, when it is not zero, writes a summary.

API and git errors only print the warning "could not post the history rewrite notice: ...".
Exit status: always 0.

## `cropshare prune`

Trusted. Deletes expired history rewrite records. It takes no flags.

1. Reads `history_rewrite_record_days` from the default branch's configuration (30 when it is
   missing or invalid, with a warning when it cannot be read or is invalid).
2. Lists every ref under `refs/cropshare/audit/` with `git ls-remote`.
3. For each record, reads its pull request from the API. It deletes the ref (`git push` of an empty
   source) when the pull request does not exist (404), or is closed or merged and was closed at
   least that many days ago. Records of open pull requests are kept. Needs `contents: write` and
   `pull-requests: read`.
4. Sets `deleted` and writes a summary with the numbers deleted and kept.

Exit status: 0, or 1 with an error annotation ("pruning history rewrite records failed: ...") on
API or git errors.

## `cropshare command`

Trusted. Handles a pull request comment whose first non-empty line is `cropshare autofix` or
`cropshare run` (words compared case-insensitively, extra whitespace ignored, nothing else on the
line).

| Flag | Default | Meaning |
| --- | --- | --- |
| `--workflow` | `''` | File name of the check workflow whose runs `cropshare run` re-runs. Empty finds runs that call `cropshareci/hooks/.github/workflows/check.yml`. |

Behaviour:

1. Acts only when `GITHUB_EVENT_NAME` is `issue_comment`, the action is `created` and the issue is
   a pull request. Otherwise sets `command` to empty and exits 0.
2. Ignores the comment (notice, `command` empty, exit 0) unless its author association is
   `OWNER`, `MEMBER` or `COLLABORATOR`, or the commenter opened the pull request.
3. Sets `command`, adds a `+1` reaction (a failure here is only a warning) and reads the pull
   request. A closed pull request ends the command.
4. `autofix`: sets `pr`, `head_sha` and `base_sha` for the `comment autofix` job, which re-runs
   `check.yml` with `force-autofix: true`. Nothing is pushed by this command itself.
5. `run`: lists workflow runs for the pull request head commit (all runs that reference
   `check.yml`, or runs of `--workflow`), newest first, skips runs held as `action_required`, and
   re-runs the newest with `POST /repos/{repo}/actions/runs/{id}/rerun`.

Reply comments it may post: "`cropshare run`: no check run found for `<sha>`." (or "no
`<workflow>` run found" with `--workflow`), and "`cropshare run`: could not re-run run `<id>`
(`<status>`)."

| Output | Value |
| --- | --- |
| `command` | `autofix`, `run`, or empty when the comment was ignored |
| `pr`, `head_sha`, `base_sha` | set for `autofix` on an open pull request, otherwise unset |

Exit status: 0 when it handled, ignored or declined the command; 1 when the re-run request or an
API call failed. User documentation is in [comment-commands.md](comment-commands.md).

## `cropshare autoupdate`

Trusted. Runs `pre-commit autoupdate` on the base branch and opens, refreshes or closes the
update pull request.

| Flag | Default | Meaning |
| --- | --- | --- |
| `--force` | off | Ignore `autoupdate_schedule`. Also implied when `GITHUB_EVENT_NAME` is `workflow_dispatch`. |
| `--app-slug` | `''` | GitHub App slug for the commit author. |
| `--sandbox` | `none` | `none` runs `pre-commit autoupdate` directly; `docker` runs it in a container. |
| `--image` | `ghcr.io/pre-commit-ci/runner-image:latest-full` | Image for `--sandbox docker`. |
| `--docker` | `docker` | Container CLI executable for `--sandbox docker`. |
| `--timeout` | `900` | Seconds allowed for `pre-commit autoupdate`. |

Behaviour:

1. Reads the configuration from the default branch through the API; when `ci.autoupdate_branch`
   is set, reads it again from that branch, which becomes the base.
2. When that configuration has `ci.autoupdate: false` and the run is not forced, exits 0 with the
   notice "scheduled autoupdate is turned off (ci.autoupdate: false); run it manually to update
   the hooks". With `--force` (or on `workflow_dispatch`) it carries on.
3. Unless forced, exits 0 with a notice when the schedule is not due: `weekly` always runs,
   `monthly` runs on days 1 to 7, `quarterly` on days 1 to 7 of January, April, July and October
   (UTC).
4. Clones the base branch at depth 1 into a temporary directory and runs `pre-commit autoupdate`
   with a fresh `PRE_COMMIT_HOME`. With `--sandbox docker` it runs as your user id with all
   capabilities dropped, `no-new-privileges` and `HOME=/tmp`, with network access (it has to
   clone hook repositories).
5. If the configuration is unchanged, closes an open update pull request with a comment and
   deletes the `cropshare-update-config` branch (even when no pull request is open).
6. Otherwise commits with `autoupdate_commit_msg` as the bot, force-pushes
   `cropshare-update-config`, and creates or updates the pull request against the base. The title
   is the first non-empty line of `autoupdate_commit_msg`; the body lists each changed `rev`, with
   compare links for `https://github.com` repositories and for the `GITHUB_SERVER_URL` host.

`CROPSHARE_PUSH_TOKEN`, when set, is used for the push and for the pull request API calls, so CI
runs on the update pull request.

| Output | Value |
| --- | --- |
| `updated` | `true` when the update branch was pushed |
| `pr` | URL of the update pull request, or empty |

Exit status: 0 when it updated, found nothing to update, was not due or is turned off; 1 when
`GITHUB_REPOSITORY` is unset, the configuration is missing or invalid, `pre-commit autoupdate`
failed without changing anything, or an API or git call failed. If `pre-commit autoupdate` exits
non-zero but changed some revisions, it warns and proposes those changes. User documentation is
in [autoupdate.md](autoupdate.md).
