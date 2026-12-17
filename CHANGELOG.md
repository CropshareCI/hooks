# Changelog

Releases are published as immutable GitHub releases: a `vX.Y.Z` tag never moves. The major tag
`vX` follows the latest `vX.Y.Z`.

## 2.3.0 (2026-12-17)

- Scheduled autoupdate can be turned off: `ci.autoupdate: false` in `.pre-commit-config.yaml`, or the
  `fix.yml` input `autoupdate: false`. Manual runs (`workflow_dispatch`, or `task: autoupdate` with the
  single file) still update the hooks on demand. Useful when Renovate or Dependabot updates hook
  revisions. Record clean-up keeps running.
- Manual autofix for a pull request: start the fix workflow by hand with a `pull-request` number (two
  files), or choose task `autofix` with a `pull-request` number (single file). It runs the check on that
  pull request with autofix forced, including history rewrites and the notice, like a
  `cropshare autofix` comment. New `fix.yml` input `dispatch-pr` and `cropshare pull-request` command.
- The example tests compare each example with the templates at the release commit it is pinned to, and
  require that commit to be a release tag.
- [`templates/cropshare-single-private.yml`](templates/cropshare-single-private.yml) and
  [`examples/drop-in-private/`](examples/drop-in-private/README.md): the single file without
  `pull_request_target`, for private and internal repositories. One run per pull request event.

## 2.2.0 (2026-12-17)

- Optional single-file setup: [`templates/cropshare-single.yml`](templates/cropshare-single.yml)
  replaces both workflow files. Fork pull requests are checked and fixed through
  `pull_request_target` in the same isolated way as the fix workflow's re-run, so they are fixed in
  one run; every pull request event starts two runs, one of which skips straight away. Set
  `CROPSHARE_FORK_AUTOFIX` to `false` to check forks and post their status without pushing fixes.
- On public repositories the single file needs an Actions policy that allows `pull_request_target`,
  which GitHub blocks there by default; private and internal repositories need nothing extra, and
  public repositories can keep using the two-file setup.
- `check.yml` input `push-fixes` and `cropshare autofix --report-only` post the status without
  pushing; the single file uses them when `CROPSHARE_FORK_AUTOFIX` is `false`.
- `fix.yml` input `notice-pr` posts history rewrite notices for a given pull request; notice calls
  never start autoupdate or record pruning.
- [`examples/notebooks-single-file/`](examples/notebooks-single-file/README.md): the notebook example
  with one workflow file.
- [`examples/drop-in/`](examples/drop-in/README.md): the single file with every setting written into
  it, shared between jobs through YAML anchors, so no repository variables are needed.

The two-file templates are unchanged and keep working.

## 2.1.0 (2026-12-17)

- History rewrites no longer push anything but the rewritten commits to the pull request branch. The
  fix archive is recorded in a parentless commit under the hidden ref
  `refs/cropshare/audit/pr-<N>/<old head>` in the base repository, and the rewrite is leased against
  the original head, so a failed or racing push can never leave an archive on the branch.
- The fix workflow posts a pull request comment for each record (`cropshare notice`): what was
  rewritten, the before and after heads, a link to the archive, how to reset a local checkout, and
  that the original commits remain on GitHub.
- Records expire: the fix workflow's weekly run (`cropshare prune`) deletes records of pull requests
  closed for `ci.history_rewrite_record_days` days (default 30).
- `ci.history_rewrite_notice: false` skips the record and the comment.
- `ci.changed_files_only: true` checks only the files changed since the merge base (pull requests) or
  since the previous push (pushes) instead of every file.
- One held "action required" run per rewrite instead of two.

The 2.0.0 templates keep working; no permission changes.

## 2.0.0 (2026-12-16)

Breaking: replace both workflow files with the new templates and reference `@v2`. The check
template now needs `contents: write` and `statuses: write`, because the check run pushes fixes
itself.

- No artifacts. The hooks job hands the fix to a trusted `autofix` job in the same run through job
  outputs; that job never runs repository code, verifies the fix and pushes it.
- Same-repository pull requests are fixed inside the check run. Fork pull requests are re-checked by
  the fix workflow, whose hooks job stays read-only without secrets, and pushed with the push token.
- `cropshare autofix` comments re-run the check with autofix forced instead of looking for a stored
  artifact.
- History rewrites first push a commit that records the exact fix archive under `.cropshare/`, then
  force-push the rewritten history over it, so the pull request timeline keeps a record.
- Runner groups: `runner-group` / `runner-labels` and `fix-runner-group` / `fix-runner-labels`
  inputs, set from the `CROPSHARE_RUNNER_GROUP`, `CROPSHARE_RUNNER_LABELS`,
  `CROPSHARE_FIX_RUNNER_GROUP` and `CROPSHARE_FIX_RUNNER_LABELS` variables.
- Workflow names no longer matter to `cropshare run`: it finds the check run by the reusable
  workflow it calls, and skips runs held for approval.
- `@v2.0.0` (or the release commit) now pins the Python code as well as the workflows: release
  commits point their internal references at their own tag.
- Full documentation under [`docs/`](docs/index.md) and a complete notebook example in
  [`examples/notebooks/`](examples/notebooks/README.md).

## 1.0.0 (2026-12-16)

First release.

- Reusable workflows `check.yml` and `fix.yml` with consumer templates, running on GitHub-hosted
  `ubuntu-latest` by default or on your own runners by label or runner group.
- Hooks run in `ghcr.io/pre-commit-ci/runner-image`, with an optional Docker sandbox without network
  access.
- Autofix pushed back to pull requests by a trusted job that never runs pull request code, with the
  `cropshare/pre-commit` commit status for branch protection.
- `ci.history_rewrite` to clean matching files, such as notebooks, in every commit of a pull request.
- `cropshare autofix` and `cropshare run` comment commands.
- Scheduled autoupdate pull requests.
- The `cropshare-version` input to run unreleased code.
- Third-party actions pinned by commit SHA and kept current by Dependabot.
