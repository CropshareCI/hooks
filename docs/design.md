# Cropshare hooks — design

Cropshare hooks gives a repository everything pre-commit.ci offers, built from GitHub
Actions workflows that run on the repository owner's own runners (labels or runner groups).
The GitHub version is the primary target. The core hook runner is kept independent of
GitHub so the Cropshare dci engine can drive it later.

Repository: `cropshareci/hooks`. Python package: `cropshare` (console script `cropshare`).

## Moving parts

| Piece | Where | Trust |
| --- | --- | --- |
| `cropshare run` | `cropshare/hooks.py` | untrusted: executes hook code from the pull request |
| `cropshare autofix` | `cropshare/autofix.py` | trusted: never executes repository code |
| `cropshare command` | `cropshare/commands.py` | trusted |
| `cropshare autoupdate` | `cropshare/autoupdate.py` | trusted: runs `pre-commit autoupdate`, which only clones hook repos |
| `cropshare config` | `cropshare/cli.py` | either |
| shared helpers | `config.py`, `github.py`, `gitutil.py`, `ghactions.py` | — |
| reusable workflows | `.github/workflows/check.yml`, `.github/workflows/fix.yml` | check = untrusted, fix = trusted |
| composite action | `actions/setup/action.yml` | installs the package into a venv |
| consumer templates | `templates/cropshare.yml`, `templates/cropshare-fix.yml` | copied into user repos |

### Flow

1. `pull_request` / `push` → consumer `cropshare.yml` → reusable `check.yml`:
   job `hooks` (`permissions: contents: read`, no secrets) checks out the head commit and runs
   `cropshare run`. If hooks modified files it uploads the artifact `cropshare-autofix`.
   The job fails when hooks fail.
2. `workflow_run` (completed, workflow `cropshare`) → consumer `cropshare-fix.yml` → reusable
   `fix.yml` job `autofix` runs `cropshare autofix --run-id <id> --expected-sha <head_sha>`.
   It always posts the commit status `cropshare/pre-commit` for the run's head commit, then,
   for pull requests with an artifact, applies the fix and pushes.
3. `issue_comment` → `fix.yml` job `command` → `cropshare command`:
   `cropshare autofix` applies the latest artifact for the PR head with `force`;
   `cropshare run` re-runs the latest check workflow run for the PR head.
4. `schedule` (weekly cron, Monday) / `workflow_dispatch` → `fix.yml` job `autoupdate` →
   `cropshare autoupdate`.

## Configuration (`ci:` in `.pre-commit-config.yaml`)

Validated with the upstream `pre_commit_ci_config.SCHEMA`, so every pre-commit.ci key keeps its
meaning: `autofix_commit_msg`, `autofix_prs`, `autoupdate_branch`, `autoupdate_commit_msg`,
`autoupdate_schedule` (weekly|monthly|quarterly), `skip`, `submodules`. Default messages are
Cropshare-branded (`config.DEFAULT_*`). The update branch is `cropshare-update-config`.

Cropshare extension: `history_rewrite: [glob, ...]`. When an autofix touches files matching these
patterns, the pull request's commits are rewritten so the cleaned content is what every commit
contains (for example, notebook outputs stripped by `nbstripout` never appear in history),
instead of adding a fix commit on top. `CIConfig.rewrites(path)` matches a pattern against the
full path or the basename.

## Environment

Read through `ghactions.env`:

- `GITHUB_TOKEN` / `CROPSHARE_TOKEN` (the latter wins): API token. In workflows this is
  `github.token`. Pushes made with it do not trigger new workflow runs.
- `CROPSHARE_PUSH_TOKEN` (optional): GitHub App installation token or PAT. Needed to push to
  fork branches; pushes made with it do trigger workflows. In `fix.yml` it comes from
  `actions/create-github-app-token` (secrets `app-client-id` + `app-private-key`, mapped from the
  repository secrets `CROPSHARE_APP_CLIENT_ID` / `CROPSHARE_APP_PRIVATE_KEY`) or from the `push-token`
  secret (`CROPSHARE_PUSH_TOKEN`).
- `GITHUB_REPOSITORY`, `GITHUB_API_URL`, `GITHUB_SERVER_URL`, `GITHUB_EVENT_NAME`,
  `GITHUB_EVENT_PATH`, `GITHUB_OUTPUT`, `GITHUB_STEP_SUMMARY`, `GITHUB_RUN_ID`.

`cropshare run` must work with none of these set: everything it needs comes from arguments and the
working directory.

## Retrigger policy (`--retrigger never|always`, default `never`)

- `never`: same-repository pull requests are pushed with the API token so no new CI run starts.
  After the push, `cropshare autofix` posts `cropshare/pre-commit` on the new head:
  `success` when the artifact says `clean_after_fix: true`, otherwise `failure`.
  Fork pull requests need `CROPSHARE_PUSH_TOKEN`; that push does start CI.
- `always`: push with `CROPSHARE_PUSH_TOKEN` when set (falls back to the API token).

Required checks should target the commit status context `cropshare/pre-commit`.

## Artifact `cropshare-autofix`

A directory uploaded as one artifact:

- `cropshare.json`:
  ```json
  {
    "version": 1,
    "pr": 12,
    "head_sha": "<sha the hooks ran on>",
    "base_sha": "<pull request base sha or empty>",
    "clean_after_fix": true,
    "rewrite": null
  }
  ```
  or with `"rewrite": {"base": "<merge-base sha>", "old_head": "<sha>", "new_head": "<sha>",
  "commits": 3, "bundle": "cropshare-rewrite.bundle", "remaining_patch": "cropshare-remaining.patch" | null}`.
- `cropshare.patch`: `git diff --binary HEAD` after the hooks ran (the full fix against `head_sha`).
- `cropshare-rewrite.bundle` (optional): `git bundle create` of `<base>..<new_head>`.
- `cropshare-remaining.patch` (optional): fixes not covered by the rewrite, as a diff against `new_head`.

Everything in the artifact is untrusted input to the trusted side.

## `cropshare run` (hooks.py) — `main(args) -> int`

Arguments: `--sandbox none|docker`, `--image`, `--docker`, `--artifact-dir`, `--pr`, `--base-sha`,
`--install-timeout`, `--run-timeout`. Working directory: checkout of the head commit (may be shallow).

1. Load config (`config.load`). On `ConfigError`: annotation, summary, output `result=error`, exit 1.
2. If `ci.submodules`: `git submodule update --init --recursive`.
3. Install: `pre-commit install-hooks`. Docker sandbox: network on, a temp dir holding only a
   `git init`ed copy of the config mounted as the working dir, cache mounted read-write.
4. Run: `pre-commit run --all-files --show-diff-on-failure --color=always` with `SKIP`.
   Docker sandbox: `--network none`, repo mounted read-write at the same absolute path, cache
   mounted read-only, `--user uid:gid`, `--cap-drop ALL`, `--security-opt no-new-privileges`,
   `HOME=/tmp`, and `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0=*`.
   Cache dir: `PRE_COMMIT_HOME` if set, else `~/.cache/cropshare/pre-commit`; with docker the
   cache directory is keyed by a hash of the config's `repos` so concurrent repos don't collide.
   Without a sandbox, call `pre-commit` from `PATH`, falling back to `sys.executable -m pre_commit`.
5. If tracked files changed (`gitutil.has_tracked_changes`): write `cropshare.patch`, run the hooks a
   second time to compute `clean_after_fix`.
6. History rewrite when `--pr` is set, `ci.history_rewrite` is non-empty and the patch touches a
   matching path: deepen the shallow clone until the merge-base with `--base-sha` is present, require
   linear history (no merges in `base..HEAD`, at most 250 commits), then for each commit in order:
   check it out in a separate worktree, run the hooks with `--files` on matching files that differ
   from the merge-base, stage only those files, `write-tree`, and `commit-tree` onto the new parent
   with the original author/committer name, email and date and the original message. If nothing
   changed, skip the rewrite. `remaining_patch` = diff of the fixed working tree against `new_head`.
   On any rewrite failure: warning, fall back to the plain patch.
7. Step summary: result, hooks log (ANSI stripped, truncated), what will happen next.
8. Outputs: `result` (passed|failed|error), `fixable` (bool), `rewrite` (bool). Exit 0 only when passed.

## `cropshare autofix` (autofix.py)

Public function used by both `main` and `commands.py`:

```python
def apply(
    gh: GitHub,
    repo: str,
    *,
    run_id: int,
    expected_sha: str,
    pr: int = 0,
    force: bool = False,
    app_slug: str = "",
    push_token: str = "",
    retrigger: str = "never",
    run_url: str = "",
) -> AutofixResult
```

`AutofixResult` is a dataclass with `pushed: bool`, `sha: str`, `rewritten: bool`, `message: str`.

`main(args)`:
1. From a `workflow_run` event: run id, `head_sha`, triggering event, conclusion and `html_url`.
   Post `cropshare/pre-commit` on `head_sha` (success/failure; skip for cancelled/skipped).
2. Only for triggering event `pull_request`, call `apply`.

`apply`:
1. Find the artifact `cropshare-autofix` in the run (`GET repos/{repo}/actions/runs/{id}/artifacts`),
   download the zip with `gh.download`, extract safely (reject absolute paths, `..`, size > 100 MB).
2. `pr` from argument or artifact; `GET repos/{repo}/pulls/{pr}`. Stop unless open, the head sha
   equals `expected_sha`, and the artifact's `head_sha` matches too.
3. Config at the head sha through `gh.file_at` + `config.parse_text`. Unless `force`, stop when
   `autofix_prs` is false (message tells people to comment `cropshare autofix`).
4. Push target: head repo and ref. Fork without `maintainer_can_modify`, or deleted head repo: stop.
5. Fetch the head with depth `pull.commits + 1` into a temp repo (`gitutil.fetch_checkout`).
   Loop guard: unless `force`, stop if the head commit author email equals the bot email
   (`gh.bot_identity(app_slug)`).
6. Rewrite path (artifact has `rewrite` and the head config has `history_rewrite`): fetch the bundle,
   check `old_head == expected_sha`, the same number of commits in `base..old_head` and
   `base..new_head`, identical author/committer identity, dates and messages pair by pair, every
   changed path satisfies `rewrites()`, then apply `remaining_patch` as an autofix commit when present.
   The final tree must equal the tree of `old_head` with `cropshare.patch` applied. Push with
   `--force-with-lease=refs/heads/<ref>:<old_head>`.
7. Plain path: `git apply --index` the patch, commit with `autofix_commit_msg` as the bot, push.
8. With a non-retriggering push, post `cropshare/pre-commit` on the new head as described above.

## `cropshare command` (commands.py) — `main(args) -> int`

Event `issue_comment` (action `created`) on a pull request. Command = first non-empty line of the
body, case-insensitive: `cropshare autofix` or `cropshare run`. Authorised when
`author_association` is OWNER, MEMBER or COLLABORATOR, or the commenter opened the pull request.
Acknowledge with a `+1` reaction. `autofix`: find the most recent completed run of `--workflow` for
the head sha that has the artifact, call `autofix.apply(force=True, ...)`; if none, comment that
there is nothing to fix. `run`: `POST repos/{repo}/actions/runs/{id}/rerun` on the most recent run
of `--workflow` for the head sha. Output `command`.

## `cropshare autoupdate` (autoupdate.py) — `main(args) -> int`

1. Base branch: `ci.autoupdate_branch` or the repository default branch; config read from it via API.
2. Unless `--force` or the event is `workflow_dispatch`, check the schedule: weekly is always due
   (the cron is weekly), monthly when `day <= 7`, quarterly when `day <= 7` in Jan/Apr/Jul/Oct.
3. Clone the base branch (depth 1), run `pre-commit autoupdate` (sandbox none or docker with network).
4. Diff `rev` per repo before/after. Body:
   `- [github.com/psf/black: 23.1.0 → 23.3.0](https://github.com/psf/black/compare/23.1.0...23.3.0)`
   (compare links only for github.com repos).
5. No change: close an open update pull request and delete the branch.
6. Change: commit with `autoupdate_commit_msg` as the bot, force-push `cropshare-update-config`,
   create or update the pull request. Use `CROPSHARE_PUSH_TOKEN` for the push and the pull request
   API calls when set, so CI runs on it.

## Runner targeting

Every reusable workflow takes `runs-on` as JSON: `"self-hosted"`, `["self-hosted","linux"]` or
`{"group":"cropshare","labels":["linux"]}`, used as `runs-on: ${{ fromJSON(inputs.runs-on) }}`.
`fix.yml` takes `fix-runs-on` separately. Both default to `"ubuntu-latest"`, so a repository in any
organisation works without configuration; under Cropshare dci that label also maps onto Cropshare
runners. Templates read `vars.CROPSHARE_RUNS_ON` and
`vars.CROPSHARE_FIX_RUNS_ON` so an organisation can point every repository at a runner group with
one Actions variable.

## Implementation notes

Decisions made while building, beyond the sections above.

### Workflows

- `check.yml` takes `image` (job container; an empty string runs on the host, which the runner
  treats as "no container") and a separate `sandbox-image` for `--sandbox docker`, because a host
  job still needs an image for the sandbox.
- `PRE_COMMIT_HOME` and the artifact directory come from `$RUNNER_TEMP` through `GITHUB_ENV`, since
  `${{ runner.temp }}` gives the host path inside container jobs.
- Hook environments use `actions/cache/restore` + `actions/cache/save` so failing runs still save
  the cache.
- Every third-party action is pinned to a full commit SHA; Dependabot (`.github/dependabot.yml`)
  keeps the pins and the uv lockfile current.

### `cropshare run`

- Without `--artifact-dir` nothing is written and no rewrite is attempted.
- Install failures, run timeouts and submodule failures give `result=error`.
- The docker sandbox mounts the cache at `/cropshare-cache` in both phases and drops capabilities in
  the install phase too, because the config comes from the pull request.
- Rewrite hook runs use the head commit's config through `--config`.
- The bundle carries one ref, `refs/cropshare/rewrite`, with the merge-base as its prerequisite.
  Rewritten commits drop `gpgsig` and other extra headers; commits whose tree is unchanged before
  the first rewritten commit keep their original sha.

### `cropshare autofix` and `cropshare command`

- `apply` also reads `repos/{repo}/actions/runs/{id}` and stops unless the run's head sha and head
  repository match the pull request.
- Artifacts with more than 64 entries are rejected, as are zips over the size cap.
- A rejected rewrite logs why and falls back to the plain fix commit.
- Both commands exit 0 when they decline to push and 1 on errors or hostile artifacts;
  `cropshare command` comments on the pull request when autofix or a re-run fails.
- Pushes that touch `.github/workflows` need a push token with the Workflows permission;
  `GITHUB_TOKEN` cannot push them.

### `cropshare autoupdate`

- The config is read from the default branch and, when `ci.autoupdate_branch` is set, again from
  that branch.
- Compare links are added for github.com and for the configured https Enterprise host.
- With no change, the update branch is deleted even when no pull request is open.
- A failed autoupdate that changed nothing exits 1 and leaves the pull request alone.

## Cropshare dci

dci runs a repository's `.github/workflows` through its GitHub App bridge, on Cropshare runners
rather than GitHub Actions self-hosted runners. Point `CROPSHARE_RUNS_ON` at labels the pool
resolves, for example `["self-hosted","linux","x64"]`.

State as of dci main `f503ab8a`:

- Available: `GITHUB_*` identity variables and the event payload (`GITHUB_EVENT_PATH`), `runs-on`
  expressions, scalar `container:`, `GITHUB_ACTION_PATH` in composite actions, SHA-pinned remote
  actions, and remote reusable workflows (`owner/repo/path@ref`) behind the engine flag
  `--remote-reusable`, which must be on for `uses: cropshareci/hooks/...@v1` to resolve.
- Missing: `workflow_run` and `issue_comment` triggers, forge write-back with scoped per-job tokens,
  cross-run `download-artifact`, and an opt-out from reusing a finished job's result for the same
  repository, commit and job definition.

So on dci today `check.yml` can run, but the `fix.yml` paths (autofix after a check, comment
commands, scheduled autoupdate) cannot fire until those land. Container `volumes`, `options` and
`credentials` are still ignored. `cropshare run` stays usable from a plain checkout either way.
