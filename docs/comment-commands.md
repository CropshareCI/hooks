# Comment commands

Two commands can be given as a comment on a pull request:

| Command | Does |
| --- | --- |
| `cropshare autofix` | Runs the check again on the pull request's head commit and pushes the fix, even when `autofix_prs` is `false`. |
| `cropshare run` | Re-runs the most recent check run for the pull request's head commit. |

They replace pre-commit.ci's `pre-commit.ci autofix` and `pre-commit.ci run`. Both are handled by
the `command` job of the **cropshare fix** workflow, so `cropshare-fix.yml` must be on the default
branch. From the release after v2.2.0 the same autofix can also be
[started by hand](#starting-an-autofix-by-hand), without a comment.

## Writing a command

The comment must start with `cropshare ` and its first line must be exactly the command. Case and
extra spaces inside the line do not matter; any lines after the first are ignored.

```text
cropshare autofix
```

```text
cropshare run

The first run timed out on a slow runner.
```

These are not recognised:

| Comment | Why |
| --- | --- |
| `please cropshare autofix` | does not start with `cropshare ` |
| a blank line, then `cropshare autofix` | does not start with `cropshare ` |
| `cropshare autofix now` | the first line is not exactly the command |
| an edited comment | only newly created comments count |
| a comment on an issue | only pull requests are handled |

Any new pull request comment that starts with `cropshare ` starts the command job. If it is not a
command, the job ends without doing anything.

## Who can use them

A command is accepted when the commenter:

- has the author association `OWNER`, `MEMBER` or `COLLABORATOR` on the repository, or
- opened the pull request.

Commands from anyone else are ignored: there is no reaction and no reply, only a notice in the job
log ("ignoring `cropshare autofix` from LOGIN: not authorised").

An accepted command gets a +1 reaction on the comment. If the pull request is closed, nothing else
happens.

## `cropshare autofix`

1. The `command` job reads the pull request and hands its number, head commit and base commit to
   the `comment autofix` job.
2. `comment autofix` calls `check.yml` for that head commit with `force-autofix: true`. Its hooks
   job runs the hooks afresh, read-only and without secrets, as on a pull request but without the
   hook cache (it neither restores nor saves it).
3. Its autofix job posts `cropshare/pre-commit` on the head commit and pushes the fix with `force`:
   - `autofix_prs: false` is ignored;
   - the loop guard, which stops an automatic fix on top of the bot's own commit, is skipped.

Everything else still applies: the pull request head must still be the commit that was checked,
fork pull requests need a push token and must allow edits from maintainers, and
[history rewrite](history-rewrite.md) is used when configured. With the default `retrigger: never`,
a same-repository fix is pushed with `GITHUB_TOKEN` and the status is posted on the fix commit.
Set `retrigger` in `cropshare-fix.yml` to change that for comment fixes:

```yaml
    with:
      retrigger: always
```

The outcome is in the run's summary (Actions, cropshare fix); no reply comment is posted. Because
the command always runs a fresh check, it also posts `cropshare/pre-commit` on the head commit
again. Without the cache it installs every hook environment from scratch, so it is slower than a
normal check; the `install-timeout` input of `fix.yml` sets its limit.

### Starting an autofix by hand

From the release after v2.2.0, the same autofix can be started from the Actions tab instead of a
comment:

| Setup | How |
| --- | --- |
| Two files | Actions, **cropshare fix**, Run workflow, with `pull-request` set to the pull request number. |
| Single file or its private variant | Actions, **cropshare**, Run workflow, with task `autofix` and `pull-request` set to the pull request number. |

Or from the command line:

```bash
gh workflow run cropshare-fix.yml -f pull-request=42
gh workflow run cropshare.yml -f task=autofix -f pull-request=42
```

The fix workflow's `dispatch` job checks that the pull request is open (the run fails if it is not
or does not exist) and its `dispatch-autofix` job re-runs the check exactly as `comment autofix`
does above: autofix forced, history rewrite when configured, the status, and the
[notice](history-rewrite.md#in-the-fix-workflow) afterwards. There is no authorisation check
beyond GitHub's own: starting a workflow by hand needs write access to the repository. Leaving
`pull-request` at `0` runs autoupdate instead (two files); task `autofix` without a number does
nothing (single file).

## `cropshare run`

Re-runs the most recent check run for the pull request's head commit, through the same API as the
"Re-run all jobs" button in the Actions tab.

The check run is found by the reusable workflow it calls: any workflow run for the head commit that
references `cropshareci/hooks/.github/workflows/check.yml` counts, whatever your workflow file or
workflow name. Runs held as "action required" are skipped, because they cannot be re-run without
approval.

| Situation | Reply |
| --- | --- |
| No check run for the head commit | `` `cropshare run`: no check run found for `<sha>`. `` |
| GitHub refuses the re-run, for example while that run is still in progress | `` `cropshare run`: could not re-run run <id> (<HTTP status>). `` |

A successful re-run gets no reply beyond the reaction; the new attempt shows up in the pull
request's checks.

After a fix pushed with `GITHUB_TOKEN`, the head commit's only check run is the held one, so
`cropshare run` replies that there is no check run. Use `cropshare autofix` to check that commit
again.

### Restricting `cropshare run` to one workflow file

If several of your workflows call `check.yml`, name the one to re-run with the `workflow` input of
`fix.yml`. The reply then names the file (`` no `checks.yml` run found ``).

```yaml
jobs:
  cropshare:
    uses: cropshareci/hooks/.github/workflows/fix.yml@v2
    with:
      workflow: checks.yml
```

Keep the other `with:` and `secrets:` lines of the template. The `workflow` input only affects
`cropshare run`.
