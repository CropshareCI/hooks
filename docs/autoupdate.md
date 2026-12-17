# Autoupdate

Autoupdate runs `pre-commit autoupdate` on a schedule and proposes the new hook revisions as a pull
request, as pre-commit.ci does. It is the `autoupdate` job of the **cropshare fix** workflow.

## Schedule

The template runs the job every Monday at 06:17 UTC:

```yaml
on:
  schedule:
    - cron: '17 6 * * 1'
```

`autoupdate_schedule` in the `ci:` section then decides whether a scheduled run makes changes. The
date is checked in UTC when the job runs.

| `autoupdate_schedule` | A scheduled run updates when | With the weekly cron, that is |
| --- | --- | --- |
| `weekly` (default) | always | every Monday |
| `monthly` | the day of the month is 1 to 7 | the first Monday of each month |
| `quarterly` | the day is 1 to 7 and the month is January, April, July or October | the first Monday of each quarter |

A run that is not due ends early with the notice "autoupdate schedule is monthly; not due today".

If you change the cron, keep these rules in mind: with a daily cron, `monthly` would update on seven
days in a row.

GitHub disables scheduled workflows in public repositories after 60 days without repository
activity. Re-enable the workflow from the Actions tab if that happens.

### Running it now

Running the **cropshare fix** workflow by hand (`workflow_dispatch`) with the `pull-request` input
left at `0` runs the autoupdate job (and the
[record clean-up](history-rewrite.md#in-the-fix-workflow) job), and forces an update regardless of
the schedule, even when scheduled autoupdate is [turned off](#turning-autoupdate-off):

```bash
gh workflow run cropshare-fix.yml
```

Or use Actions, cropshare fix, Run workflow. With the
[single-file template](getting-started.md#option-b-one-file), run the **cropshare** workflow with
task `autoupdate` instead. (A `pull-request` number other than `0`, or task `autofix`, runs a
[manual autofix](comment-commands.md#starting-an-autofix-by-hand) instead of autoupdate.)

## What a run does

1. Reads `.pre-commit-config.yaml` from the default branch. If `autoupdate_branch` is set, reads it
   again from that branch, which becomes the base branch.
2. On a scheduled run, if that configuration has `autoupdate: false`, stops with the notice
   "scheduled autoupdate is turned off (ci.autoupdate: false); run it manually to update the
   hooks". Manual runs carry on.
3. Checks the schedule (skipped for manual runs).
4. Clones the base branch and runs `pre-commit autoupdate`, which clones the hook repositories but
   runs none of their code. It is allowed 900 seconds. The `autoupdate-sandbox: docker` input runs
   it in a container instead; see [Workflows](workflows.md).
5. If nothing changed, closes any open update pull request with the comment "Every hook is up to
   date on the base branch, so this update is no longer needed. Closing." and deletes the update
   branch.
6. If revisions changed, commits them, force-pushes the branch `cropshare-update-config`, and opens
   the update pull request, or updates the title and body of the one already open.

If `pre-commit autoupdate` fails but managed to update some repositories, the job logs a warning
and proposes the updates it could make. If it fails and changed nothing, the job fails.

## The branch, commit and pull request

| Item | Value |
| --- | --- |
| Branch | `cropshare-update-config`, rebuilt from a fresh clone of the base branch and force-pushed on every run |
| Base | `autoupdate_branch`, or the default branch |
| Commit message | `autoupdate_commit_msg`, default `[cropshare] pre-commit autoupdate` |
| Commit author | `github-actions[bot]`, or `<app-slug>[bot]` with a GitHub App |
| Pull request title | The first non-empty line of the commit message |

Because the branch is rebuilt on every run, commits you add to it by hand are replaced by the next
update.

The pull request body lists each repository whose `rev` changed. For repositories on github.com
(or on the GitHub server the workflow runs on, when it uses https) each line links to the compare
view:

```markdown
updates:
- [github.com/pre-commit/pre-commit-hooks: v5.0.0 → v6.0.0](https://github.com/pre-commit/pre-commit-hooks/compare/v5.0.0...v6.0.0)
- [github.com/kynan/nbstripout: 0.8.1 → 0.9.2](https://github.com/kynan/nbstripout/compare/0.8.1...0.9.2)
- gitlab.com/example/hooks: v1.0 → v1.1
<!-- cropshare-autoupdate -->
```

`local` and `meta` repositories are not listed.

## Turning autoupdate off

From the release after v2.2.0, scheduled autoupdate can be turned off, for example when Renovate or
Dependabot already updates hook revisions. Manual runs (see [Running it now](#running-it-now)) still
update the hooks on demand. There are two ways:

| Where | Setting | Effect |
| --- | --- | --- |
| `.pre-commit-config.yaml` on the default branch (or on `autoupdate_branch`) | `ci: autoupdate: false` | A scheduled run still starts the job, which stops at once with the notice "scheduled autoupdate is turned off (ci.autoupdate: false); run it manually to update the hooks". Nothing is cloned, pushed or opened. A manual run updates as usual. See [Configuration](configuration.md#autoupdate). |
| The fix workflow's `with:` (in `cropshare-fix.yml`, or in the `fix` job of the single file) | `autoupdate: false` | The `autoupdate` job is skipped on scheduled runs; a manual run still starts it. See [Workflows](workflows.md#fixyml). |

Neither affects the rest of the fix workflow. The weekly schedule keeps running, because it also
starts the `prune records` job that deletes expired
[history rewrite records](history-rewrite.md#in-the-fix-workflow), and comment commands work as
before. An open update pull request from earlier runs is left as it is; close it and delete the
`cropshare-update-config` branch by hand if you no longer want it.

The pinned versions in the examples reference v2.2.0, which has neither the key nor the input. Use
`@v2` or a later release before relying on them: on v2.2.0, `ci.autoupdate` is ignored, and
`fix.yml` rejects `autoupdate` as an unknown input.

## Tokens and CI on the update pull request

| Setup | Push and pull request made with | CI on the update pull request |
| --- | --- | --- |
| No push token | `GITHUB_TOKEN` | None. GitHub does not start workflows for pull requests and pushes made with `GITHUB_TOKEN`. |
| GitHub App or `CROPSHARE_PUSH_TOKEN` | The push token | Runs normally. |

Without a push token:

- "Allow GitHub Actions to create and approve pull requests" must be enabled for the organisation
  and the repository, or the job fails when it opens the pull request. See
  [Troubleshooting](troubleshooting.md#autoupdate-fails-with-github-actions-is-not-permitted-to-create-or-approve-pull-requests).
- To get the required `cropshare/pre-commit` status on the update pull request, start a check run
  yourself, either by running the check workflow on the update branch:

  ```bash
  gh workflow run cropshare.yml --ref cropshare-update-config
  ```

  or by closing and reopening the pull request. The run's autofix job posts the status on the
  branch's head commit. A `workflow_dispatch` run never pushes a fix.

To have CI run on update pull requests automatically, configure a GitHub App or a push token; see
[Tokens and security](tokens-and-security.md).
