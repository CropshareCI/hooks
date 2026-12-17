# Architecture

Cropshare hooks gives a repository what pre-commit.ci offers, built from GitHub Actions reusable
workflows that run on GitHub-hosted runners or on the repository owner's own runners. GitHub is the
primary target. The hook runner (`cropshare run`) is kept independent of GitHub so other engines,
such as Cropshare dci, can drive it.

Repository: `cropshareci/hooks`. Python package: `cropshare` (console script `cropshare`,
Python 3.11 or later).

## Moving parts

| Piece | Where | Trust |
| --- | --- | --- |
| `cropshare run` | `cropshare/hooks.py` | untrusted: executes hook code from the pull request |
| `cropshare autofix` | `cropshare/autofix.py` | trusted: never executes repository code |
| `cropshare fork`, `cropshare command` | `cropshare/commands.py` | trusted |
| `cropshare notice`, `cropshare prune` | `cropshare/records.py` | trusted: comment on and expire history rewrite records |
| `cropshare autoupdate` | `cropshare/autoupdate.py` | trusted: runs `pre-commit autoupdate`, which only clones hook repositories |
| `cropshare config` | `cropshare/cli.py` | either |
| Reusable workflows | `.github/workflows/check.yml`, `.github/workflows/fix.yml` | `check.yml`: untrusted `pre-commit` job, trusted `autofix` job; `fix.yml`: trusted |
| Composite action | `actions/setup/action.yml` | installs the package into a venv |
| Consumer templates | `templates/cropshare.yml` and `templates/cropshare-fix.yml`, or `templates/cropshare-single.yml` (or `cropshare-single-private.yml`) alone | copied into user repositories |

## Module map

| Module | Contents |
| --- | --- |
| `cli.py` | argparse parser for the eight subcommands; `config` is implemented here, the others are imported lazily (`fork` calls `commands.fork_main`, `notice` and `prune` call `records.notice_main` and `records.prune_main`, the rest `<module>.main`). |
| `config.py` | Constants (`CONFIG_FILE`, `UPDATE_BRANCH = "cropshare-update-config"`, `PATCH_FILE = "cropshare.patch"`, `META_FILE = "cropshare.json"`, `COMMAND_PREFIX`, default messages), the frozen `CIConfig` dataclass with `rewrites(path)` and `skip_env`, `parse_text` (upstream `pre_commit_ci_config.SCHEMA` plus `history_rewrite`, `history_rewrite_notice`, `history_rewrite_record_days` and `changed_files_only`) and `load`. |
| `ghactions.py` | Environment access, event payload, step outputs (heredoc form for multi-line values), step summary, `::error::` / `::warning::` / `::notice::` and log groups. All of them are no-ops or plain prints outside Actions. |
| `github.py` | Minimal REST client on `urllib` with a pluggable transport: `get`, `post`, `patch`, `put`, `delete`, `paginate`, `file_at`, `clone_url`, `bot_identity`. |
| `gitutil.py` | `git` wrapper (protocol v2, `core.hooksPath=/dev/null`, no terminal prompts, credential flags removed from error messages), token extraheader, `fetch_checkout`, `has_tracked_changes`, `diff_binary`, `apply_patch`, `commit`, `push`. |
| `hooks.py` | `cropshare run`: local and Docker sandboxes, process execution with timeouts and output caps, fix files, history rewrite, summary, encoding the fix into the `fix` output. |
| `autofix.py` | `cropshare autofix`: result status, fix decoding and validation, push target selection, rewrite verification, the parentless record under `refs/cropshare/audit` (`audit_path`, `audit_ref`, `audit_commit`, `record_audit`), `apply()`. |
| `records.py` | `cropshare notice` and `cropshare prune`: listing history rewrite records with `ls-remote`, reading their trailers, the pull request comment with its `<!-- cropshare-rewrite-record <sha> -->` marker, `history_rewrite_record_days` from the default branch, expiry and deletion. |
| `commands.py` | `cropshare command`: comment parsing, authorisation, the `autofix` hand-off and the `run` re-run. `cropshare fork`: the status for a passing fork check, and the fork pull request for a failed one. |
| `autoupdate.py` | `cropshare autoupdate`: schedule check, `pre-commit autoupdate`, revision diff, update pull request lifecycle. |

## Flows

### Pull request check

```text
pull_request / push / workflow_dispatch
  -> your cropshare.yml (contents: write, statuses: write, pull-requests: read)
    -> check.yml
       job pre-commit (contents: read, no secrets, in the runner image)
         checkout head sha, depth 1
         restore cache (not in fix-workflow re-runs)
         cropshare run --pr N --base-sha B --artifact-dir $RUNNER_TEMP/cropshare-fix ...
         save cache (pull_request or push only, not in re-runs; passed or failed; no exact hit)
         outputs: result, fix (base64 zip), fix-too-large
       job autofix (needs pre-commit; contents: write, statuses: write, pull-requests: read; host)
         create App token (when configured)
         cropshare autofix --expected-sha S --pr N --result R --retrigger T --app-slug A
```

### Autofix job

`cropshare autofix` (`autofix.main`):

1. Posts `cropshare/pre-commit` on `--expected-sha` for `--result` `passed`, `failed` or `error`
   (`success`, `failure`, `error`). A 403 or 404 is a warning (read-only fork token).
2. Stops when the fix variable is empty (nothing to fix, or `CROPSHARE_FIX_TOO_LARGE`) or `--pr`
   is `0` (pushes and `workflow_dispatch` runs are never fixed).
3. Decodes the base64 strictly and calls `apply(..., allow_fork=GITHUB_EVENT_NAME != "pull_request")`.

`autofix.apply(gh, repo, *, data, expected_sha, pr=0, force=False, app_slug="", push_token="", retrigger="never", run_url="", allow_fork=True) -> AutofixResult`
(`AutofixResult` has `pushed`, `sha`, `rewritten`, `message`):

1. Extracts the zip with the limits in
   [tokens-and-security.md](tokens-and-security.md#the-handed-over-fix-is-hostile-input) and
   validates `cropshare.json`. Stops unless its `head_sha` is `expected_sha` and its `pr`, when
   set, matches `pr`.
2. Reads `repos/{repo}/pulls/{n}`. Stops unless it is open and its head is `expected_sha`.
3. Reads `.pre-commit-config.yaml` at `expected_sha` through the API. Stops if it is missing or
   invalid, or (unless `force`) when `autofix_prs` is false.
4. Chooses the push target (head repository and branch) and token, see
   [Retriggering](tokens-and-security.md#retriggering). Stops for a deleted head repository; for a
   fork when `allow_fork` is false, when `maintainer_can_modify` is false, or without a push token.
5. Fetches `expected_sha` with depth `pull.commits + 1` into a temporary repository. Stops on an
   invalid branch name, and (unless `force`) when the head commit's author email is the bot's
   (loop guard).
6. If the fix has a `rewrite` and the head configuration has `history_rewrite`, verifies and
   applies it ([autofix job side](#history-rewrite-autofix-job)). When `history_rewrite_notice` is
   true, it pushes a parentless record commit to `refs/cropshare/audit/pr-<N>/<expected_sha>` in
   the base repository (a failure is a warning). Then it pushes the rewritten head with
   `--force-with-lease=refs/heads/<ref>:<expected_sha>`. The pull request comment comes later from
   the fix workflow ([History rewrite records](#history-rewrite-records)). A rejected rewrite logs
   a warning, resets to `expected_sha` and falls through.
7. Otherwise `git apply --index` of `cropshare.patch`, commit with `autofix_commit_msg` as the bot,
   normal push. An empty result stops.
8. If the push does not retrigger CI, posts `cropshare/pre-commit` on the new head: `success` when
   `clean_after_fix` is true, else `failure`.

### Fork pull requests

```text
fork's own pull_request run: pre-commit job runs; autofix job cannot post or push (read-only)
  -> run concludes success or failure
workflow_run (completed, workflow "cropshare")
  -> your cropshare-fix.yml (default branch)
    -> fix.yml job fork (pull-requests: read, statuses: write; skipped when fork-autofix is false)
         cropshare fork
           success: posts cropshare/pre-commit success on the fork's head, no re-run
           failure: outputs pr, head_sha, base_sha
    -> fix.yml job fork-fix ("fork autofix"), after a failure
         check.yml with pr, head-sha, base-sha, timeouts, retrigger: always
           pre-commit job: checkout with allow-unsafe-pr-checkout, read-only, no hook cache
           autofix job: status on the fork commit, push to the fork with the push token
```

The re-run's `cropshare autofix` runs during a `workflow_run` event, so `allow_fork` is true.

### Comment commands

```text
issue_comment (created, on a pull request, body starts with "cropshare ")
  -> fix.yml job command (actions: write, contents: read, issues: write, pull-requests: write)
       cropshare command --workflow W
  -> fix.yml job comment-autofix ("comment autofix"), for autofix on an open pull request
       check.yml with pr, head-sha, base-sha, retrigger: <fix.yml retrigger>, force-autofix: true

workflow_dispatch with dispatch-pr N > 0 (from the release after v2.2.0)
  -> fix.yml job dispatch ("manual pull request", pull-requests: read)
       cropshare pull-request --pr N (fails unless the pull request is open)
  -> fix.yml job dispatch-autofix ("manual autofix")
       check.yml with pr, head-sha, base-sha, retrigger: <fix.yml retrigger>, force-autofix: true
  -> fix.yml job notice
```

A manual run with `dispatch-pr` 0 runs `prune records` and `autoupdate` instead; a negative value
runs neither.

The command is the first non-empty line of the body, compared case-insensitively after collapsing
whitespace: `cropshare autofix` or `cropshare run`. It is accepted from author associations
`OWNER`, `MEMBER` and `COLLABORATOR` and from the pull request's author, and acknowledged with a
`+1` reaction.

- `autofix`: outputs the pull request's number, head and base for the `comment autofix` job, which
  runs a fresh check and passes `--force` to `cropshare autofix`.
- `run`: lists `repos/{repo}/actions/runs?head_sha=<head>` and keeps runs whose
  `referenced_workflows` include `cropshareci/hooks/.github/workflows/check.yml` (or lists runs of
  the `--workflow` file), skips `action_required` runs, and calls
  `POST repos/{repo}/actions/runs/{id}/rerun` on the newest. So the caller's workflow and file
  names do not matter.

Failures of `run` are reported as a pull request comment.

### Single-file template

`templates/cropshare-single.yml` calls the same two reusable workflows from one file. On public
repositories GitHub blocks `pull_request_target` by default, so the template needs an Actions
policy allowing it there (see [Getting started](getting-started.md#option-b-one-file)); otherwise
the `pull_request_target` run fails with `startup_failure` before any job starts.

```text
pull_request (same repository) / push / workflow_dispatch task=check
  -> job check -> check.yml (as in the pull request check)
pull_request_target (fork, always)
  -> job fork -> check.yml with pr, head-sha, base-sha, retrigger: always,
                 push-fixes: vars.CROPSHARE_FORK_AUTOFIX != 'false'
       pre-commit job: checkout with allow-unsafe-pr-checkout, read-only, no hook cache
       autofix job: status on the fork commit, then the push to the fork with the push token
                    (with push-fixes false: cropshare autofix --report-only, status only)
pull_request or pull_request_target, and check or fork concluded failure
  -> job notice -> fix.yml with notice-pr: <pull request number>
       only fix.yml's notice job runs (prune and autoupdate need notice-pr == 0):
       cropshare notice --pr N
issue_comment / schedule / workflow_dispatch task=autoupdate or task=autofix
  -> job fix -> fix.yml with dispatch-pr: <pull-request> for task=autofix (-1 without a number),
                0 otherwise
       (command, comment autofix, manual pull request, manual autofix, notice, prune records,
        autoupdate)
```

Every pull request event starts a `pull_request` run and a `pull_request_target` run; the one that
does not apply has only skipped jobs. The `fork` job does in one run what the fix workflow's
`workflow_run` hop does in the two-file setup (fork check, `fork`, `fork autofix`), with the same
isolation. `notice-pr` makes `fix.yml`'s `notice` job run for that pull request whatever the event,
and keeps its `prune` and `autoupdate` jobs from starting;
`fix.yml`'s `fork` job never runs, since nothing triggers `workflow_run`.

`templates/cropshare-single-private.yml`, for private and internal repositories, drops
`pull_request_target` and the `fork` job: `check` takes every `pull_request` event, forks included,
`notice` needs only `check`, and each pull request event starts one run.

### Autoupdate

```text
schedule (Mondays 06:17 UTC) / workflow_dispatch
  -> fix.yml job autoupdate
       cropshare autoupdate [--force] --sandbox none|docker --image I --app-slug S
```

1. Base branch: `ci.autoupdate_branch`, or the default branch. The configuration is read through
   the API from the default branch and, when `autoupdate_branch` is set, again from that branch.
2. Unless `--force` or `workflow_dispatch`: `weekly` is always due (the cron is weekly), `monthly`
   when the UTC day is at most 7, `quarterly` when it is at most 7 in January, April, July or
   October.
3. Clones the base branch at depth 1 and runs `pre-commit autoupdate` (directly with a fresh
   `PRE_COMMIT_HOME`, or in a Docker container with network access).
4. Compares each repository's `rev` before and after, by position and URL, skipping `local` and
   `meta`. Body:

   ```text
   updates:
   - [github.com/psf/black: 23.1.0 → 23.3.0](https://github.com/psf/black/compare/23.1.0...23.3.0)
   <!-- cropshare-autoupdate -->
   ```

   Compare links are added for `https://github.com` and the configured `GITHUB_SERVER_URL` host
   when the path is `owner/repo`.
5. No change: closes an open update pull request with a comment and deletes the branch, even when
   no pull request is open.
6. Change: commits with `autoupdate_commit_msg` as the bot, force-pushes `cropshare-update-config`,
   and creates or updates the pull request (title: first non-empty line of the message).
   `CROPSHARE_PUSH_TOKEN` is used for the push and the pull request calls when set, so CI runs on
   it.
7. If `pre-commit autoupdate` fails and nothing changed, exits 1 and leaves the pull request
   alone. If it fails but changed something, it warns and proposes the partial update.

## The fix hand-over

`cropshare run --artifact-dir <dir>` writes the fix files into a directory. It then zips every
regular file in that directory (deflate, flat names), base64-encodes the zip and sets it as the
`fix` step output, which `check.yml` exposes as the `fix` job output and passes to the autofix job
as `CROPSHARE_FIX`. When the encoded form is longer than `FIX_OUTPUT_LIMIT` (900,000 bytes), `fix`
is empty and `fix_too_large` is `true`, because GitHub limits the size of job outputs. Nothing is
stored as an artifact.

| File | Content |
| --- | --- |
| `cropshare.json` | metadata, below |
| `cropshare.patch` | `git diff --binary HEAD` after the hooks ran: the full fix against `head_sha` |
| `cropshare-rewrite.bundle` | optional: `git bundle create` of `refs/cropshare/rewrite` with `^<base>`, so the merge base is its prerequisite |
| `cropshare-remaining.patch` | optional: fixes not covered by the rewrite, as a binary diff from `new_head` to the fixed tree |

`cropshare.json` without a rewrite:

```json
{
  "version": 1,
  "pr": 12,
  "head_sha": "<sha the hooks ran on>",
  "base_sha": "<pull request base sha, or empty>",
  "clean_after_fix": true,
  "rewrite": null
}
```

With a rewrite:

```json
{
  "version": 1,
  "pr": 12,
  "head_sha": "<sha the hooks ran on>",
  "base_sha": "<pull request base sha>",
  "clean_after_fix": true,
  "rewrite": {
    "base": "<merge-base sha>",
    "old_head": "<sha the hooks ran on>",
    "new_head": "<rewritten head sha>",
    "commits": 3,
    "bundle": "cropshare-rewrite.bundle",
    "remaining_patch": "cropshare-remaining.patch"
  }
}
```

`remaining_patch` is `null` when the rewrite covers every fix. `pr` is `0` for runs that are not
pull requests. `clean_after_fix` is the result of the second hook run on the fixed tree. Everything
in the hand-over is untrusted input to the autofix job. The same zip, byte for byte, is what the
record commit holds as `.cropshare/autofix-<sha12>.zip` under
`refs/cropshare/audit/pr-<N>/<old_head>`.

## `cropshare run`

Working directory: a checkout of the head commit (may be shallow).

1. Load the configuration. On `ConfigError` (missing file, invalid YAML or schema): error
   annotation, summary, `result=error`, exit 1. The workflows have no separate validation step.
2. If `ci.submodules`: `git submodule update --init --recursive`.
3. Install: `pre-commit install-hooks`.
4. Run: `pre-commit run --all-files --show-diff-on-failure --color=always` with `SKIP`. With
   `ci.changed_files_only`, `hook_scope` replaces `--all-files` with
   `--from-ref <merge base> --to-ref <head>`, the merge base of `--base-sha` and the head found as
   for a rewrite; an empty or all-zero `--base-sha` gives a notice and a missing merge base a
   warning, and both fall back to `--all-files`.
5. If tracked files changed: save the patch and run the hooks again to compute `clean_after_fix`.
6. With `--artifact-dir`: write `cropshare.patch`, attempt the history rewrite when its conditions
   hold, write `cropshare.json`.
7. Step summary: result, the hooks log (ANSI stripped, truncated at 60,000 characters) and what
   happens next.
8. Outputs `result` (`passed`, `failed`, `error`), `fixable`, `rewrite`, `fix`, `fix_too_large`.
   Exit 0 only when passed.

Cache directory: `PRE_COMMIT_HOME` if set, else `~/.cache/cropshare/pre-commit`. With the Docker
sandbox the cache is a subdirectory keyed by a SHA-256 of the configuration's `repos` and
`default_language_version`, so different hook definitions do not collide. Without a sandbox,
`pre-commit` comes from `PATH`, falling back to `python -m pre_commit`.

Docker sandbox: install phase with network, in a temporary `git init`ed directory holding only a
copy of the configuration, cache mounted read-write; run phase with `--network none`, the
repository mounted read-write at its own absolute path, cache mounted read-only. Both phases use
`--user uid:gid`, `--cap-drop ALL`, `--security-opt no-new-privileges`, `HOME=/tmp`,
`PRE_COMMIT_HOME=/cropshare-cache` and `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory
GIT_CONFIG_VALUE_0=*`. See [runners.md](runners.md#docker-sandbox).

### History rewrite, hooks job

Attempted only when `--artifact-dir` is set, `--pr` is non-zero, `ci.history_rewrite` is
non-empty and the fixed tree changes a path that matches it.

1. `--base-sha` is required.
2. Find the merge base of `--base-sha` and `HEAD`, deepening the shallow clone from `origin`
   (starting at 50 commits and doubling, up to 12 attempts).
3. Require linear history: no merge commits in `base..HEAD`, at least one and at most 250 commits.
4. In a temporary worktree (`.git/cropshare-rewrite`), for each commit in order: check it out,
   clean it, run `pre-commit run --color=always --config <head config> --files <files>` on the
   files that match `history_rewrite` and differ from the merge base (deleted files excluded),
   stage only those files, `write-tree`, and `commit-tree` onto the new parent with the original
   author and committer name, email and date, encoding and message. A hook's exit status is
   ignored; only a timeout stops the rewrite. Commits whose tree is unchanged before the first
   rewritten commit keep their sha.
5. If the new head equals the old head, there is nothing to rewrite.
6. The rewrite must change only paths that match `history_rewrite`.
7. Bundle `base..new_head` and write `remaining_patch` (fixed tree minus `new_head`) when non-empty.

Any failure (`RewriteError`, git error, OS error) prints a warning, removes the bundle and
remaining patch, and falls back to the plain patch.

### History rewrite, autofix job

`verify_rewrite` and `apply_rewrite` in `autofix.py` accept the rewrite only when:

1. `old_head` equals the checked commit;
2. `base` can be fetched and is an ancestor of `old_head`;
3. `base..old_head` is a linear chain of exactly `commits` single-parent commits, not more than the
   pull request's commit count;
4. the bundle unbundles and contains `new_head`;
5. `base..new_head` has the same number of commits, and the first rewritten commit has the same
   parent;
6. each commit pair has identical headers other than `tree`, `parent` and signatures (author,
   committer, dates, encoding) and an identical message;
7. every path changed between a pair matches `history_rewrite` in the configuration at the head
   commit;
8. after applying `remaining_patch` as an autofix commit (when present), the final tree equals the
   tree of `old_head` with `cropshare.patch` applied;
9. the result differs from `old_head`.

If any check fails (`RewriteRejected`), a warning is logged and a plain autofix commit is pushed
instead.

When the rewrite is accepted and `history_rewrite_notice` is true, `audit_commit` builds a commit
with no parent, authored and committed by the bot, whose tree holds only
`.cropshare/autofix-<old_head[:12]>.zip` (`audit_path`; the decoded hand-over). Its message is
`[cropshare] record the history rewrite of #<N>`, a short body, and the trailers
`Cropshare-Pull-Request`, `Cropshare-Old-Head`, `Cropshare-New-Head` and `Cropshare-Commits`.
`record_audit` pushes it with `GITHUB_TOKEN` and `--force` to
`refs/cropshare/audit/pr-<N>/<old_head>` (`audit_ref`) in the base repository, never to a branch;
a `GitError` there is logged as a warning.

The rewritten head is then force-pushed with `--force-with-lease=refs/heads/<ref>:<old_head>`, so
a failed or racing push leaves the branch as it was and can never leave the record on it.

`history_rewrite_notice: false` skips the record; the rewrite is pushed the same way. The autofix
job posts no comment: that is done later by the fix workflow (see
[History rewrite records](#history-rewrite-records)).

### History rewrite records

`records.py` works on the refs under `refs/cropshare/audit/`, listed with `git ls-remote`; a ref
name gives the pull request number and the old head (`Record`).

- `cropshare notice` (fix workflow job `notice`, `contents: read`, `pull-requests: write`): runs
  after a `workflow_run` of a `pull_request` check that concluded `failure`, and after the
  `comment autofix` re-run. `post_notices` lists the pull request's records, reads its issue
  comments, and for each record whose marker `<!-- cropshare-rewrite-record <sha> -->` is not
  there yet, fetches the record at depth 1 to read its trailers (`read_trailers`) and posts a
  pull request comment (`notice_body`): marker, heads before and after, commit count, links to the
  record commit and the archive blob, the ref, the retention from `record_days`, the reset
  commands, and that the rewrite does not erase data from GitHub. Errors are warnings and exit 0.
- `cropshare prune` (fix workflow job `prune records`, `contents: write`, `pull-requests: read`,
  on `schedule` and `workflow_dispatch`): `record_days` reads `history_rewrite_record_days` from
  the default branch's configuration (30 when it is missing or invalid). For each record,
  `expired` is true when the pull request is gone (404), or is not open and has no `closed_at` or
  was closed at least that many days ago; expired records are deleted with `git push` of an empty
  source (`delete_record`). Other API errors and git errors exit 1.

## Configuration

`ci:` in `.pre-commit-config.yaml` is validated with the upstream `pre_commit_ci_config.SCHEMA`,
so every pre-commit.ci key keeps its meaning: `autofix_commit_msg`, `autofix_prs`,
`autoupdate_branch`, `autoupdate_commit_msg`, `autoupdate_schedule`, `skip`, `submodules`. Default
messages are Cropshare-branded (`config.DEFAULT_AUTOFIX_COMMIT_MSG`,
`config.DEFAULT_AUTOUPDATE_COMMIT_MSG`). `autoupdate_branch` cannot be `cropshare-update-config`.

Cropshare extensions: `history_rewrite: [glob, ...]` (a single string is accepted as a one-item
list). `CIConfig.rewrites(path)` matches each pattern with `fnmatchcase` against the full path and
against the file name. `history_rewrite_notice: bool` (default `true`) controls the record and,
through it, the notice comment after a rewrite. `history_rewrite_record_days: int` (default `30`,
`0` or more, booleans rejected) is how long records of closed pull requests are kept.
`changed_files_only: bool` (default `false`) makes the hooks job run on files changed since the
merge base instead of all files. Any other type or value for these is a `ConfigError`. User documentation: [configuration.md](configuration.md),
[history-rewrite.md](history-rewrite.md).

## Environment

Read through `ghactions.env`:

- `CROPSHARE_TOKEN` or `GITHUB_TOKEN` (the former wins): API token; `github.token` in the
  workflows. Pushes made with it start no new workflow runs.
- `CROPSHARE_PUSH_TOKEN` (optional): App installation token or PAT. Needed to push to forks; pushes
  made with it start workflows. In the workflows it comes from `actions/create-github-app-token`
  (secrets `app-client-id` and `app-private-key`) or from the `push-token` secret.
- `CROPSHARE_FIX` and `CROPSHARE_FIX_TOO_LARGE` for `cropshare autofix`.
- `GITHUB_REPOSITORY`, `GITHUB_API_URL`, `GITHUB_SERVER_URL`, `GITHUB_EVENT_NAME`,
  `GITHUB_EVENT_PATH`, `GITHUB_OUTPUT`, `GITHUB_STEP_SUMMARY`, `GITHUB_RUN_ID`.
- `PRE_COMMIT_HOME` for `cropshare run`.

`cropshare run` must work with none of the `GITHUB_*` variables set: everything it needs comes
from arguments and the working directory. The full list per subcommand is in
[cli.md](cli.md#environment-variables).

## Implementation notes

### Workflows

- The fix travels between jobs as a job output, not an artifact, so no artifact permissions or
  retention are involved and the autofix job can run in the same workflow run.
- Same-repository pull requests are fixed inside the check run. Fork pull requests cannot be,
  because their runs get a read-only token, so the fix workflow re-runs `check.yml` for them from
  `workflow_run`, with the checkout option `allow-unsafe-pr-checkout` set only when `head-sha` is
  passed.
- `check.yml` takes `image` (job container; an empty string runs on the host, which the runner
  treats as "no container") and a separate `sandbox-image` for `--sandbox docker`, because a host
  job still needs an image for the sandbox.
- `PRE_COMMIT_HOME` and the fix directory come from `$RUNNER_TEMP` through `GITHUB_ENV`, since
  `${{ runner.temp }}` gives the host path inside container jobs.
- Hook environments use `actions/cache/restore` and `actions/cache/save`, so failing runs still
  save the cache. Saving is limited to `pull_request` and `push` events, and the fix workflow's
  re-runs (`head-sha` set) neither restore nor save it, so fork code never sees or writes the
  default branch's cache.
- Runner selection is built in the `runs-on` expression: a group input produces
  `{"group": ..., "labels": ...}`, otherwise the JSON `runs-on` input is parsed with `fromJSON`.
- The setup action uses the `pre-commit` already on `PATH` (as in the runner image) and installs
  the `hooks` extra only when there is none.
- Internal references (`actions/setup@` in both workflows, `check.yml@` in `fix.yml`) are `@main`
  on `main` and the release tag in release commits; see [development.md](development.md#release-process).
- Every third-party action is pinned to a full commit SHA; Dependabot (`.github/dependabot.yml`)
  keeps the pins and the uv lockfile current.

### `cropshare run`

- Without `--artifact-dir` nothing is written, no rewrite is attempted and `fix` is empty.
- Install failures, run timeouts and submodule failures give `result=error`.
- The Docker sandbox mounts the cache at `/cropshare-cache` in both phases and drops capabilities
  in the install phase too, because the configuration comes from the pull request.
- Rewrite hook runs use the head commit's configuration through `--config`.
- The bundle carries one ref, `refs/cropshare/rewrite`, with the merge base as its prerequisite.
  Rewritten commits drop `gpgsig` and other extra headers; commits whose tree is unchanged before
  the first rewritten commit keep their original sha.
- Captured hook output is capped at 1 MiB (the full output still streams to the log); on timeout
  the whole process group is killed, and with Docker the container is killed by name.

### `cropshare autofix`

- The expected commit and pull request number come from the workflow, never from the fix; the fix
  must agree with them.
- Archives with more than 64 entries are rejected, as are zips over the 100 MB cap.
- A rejected rewrite logs why and falls back to the plain fix commit.
- It exits 0 when it declines to push and 1 on errors or a hostile fix.
- Pushes that touch `.github/workflows` need a push token with the Workflows permission;
  `GITHUB_TOKEN` cannot push them.

### `cropshare autoupdate`

- The configuration is read from the default branch and, when `ci.autoupdate_branch` is set, again
  from that branch.
- Compare links are added for github.com and for the configured https Enterprise host.
- With no change, the update branch is deleted even when no pull request is open.
- A failed autoupdate that changed nothing exits 1 and leaves the pull request alone.

## Other engines

The state of the Cropshare dci engine is tracked in [runners.md](runners.md#cropshare-dci).
