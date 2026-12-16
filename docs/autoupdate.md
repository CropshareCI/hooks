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

Running the **cropshare fix** workflow by hand (`workflow_dispatch`) runs only the autoupdate job,
and always forces an update regardless of the schedule:

```bash
gh workflow run cropshare-fix.yml
```

Or use Actions, cropshare fix, Run workflow.

## What a run does

1. Reads `.pre-commit-config.yaml` from the default branch. If `autoupdate_branch` is set, reads it
   again from that branch, which becomes the base branch.
2. Checks the schedule (skipped for manual runs).
3. Clones the base branch and runs `pre-commit autoupdate`, which clones the hook repositories but
   runs none of their code. It is allowed 900 seconds. The `autoupdate-sandbox: docker` input runs
   it in a container instead; see [Workflows](workflows.md).
4. If nothing changed, closes any open update pull request with the comment "Every hook is up to
   date on the base branch, so this update is no longer needed. Closing." and deletes the update
   branch.
5. If revisions changed, commits them, force-pushes the branch `cropshare-update-config`, and opens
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
