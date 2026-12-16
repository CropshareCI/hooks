# History rewrite

`history_rewrite` is a Cropshare extension to the `ci:` section. It makes the fix part of every
commit in a pull request rather than a commit added on top.

The usual case is Jupyter notebook outputs. Once a notebook with outputs is committed, the outputs
stay in the repository's history even if a later commit strips them, and they are still there
after the pull request is merged. With `history_rewrite`, Cropshare rewrites the pull request's
commits so that each one already contains the cleaned notebook.

## Setup

```yaml
ci:
  history_rewrite: ['*.ipynb']

repos:
  - repo: https://github.com/kynan/nbstripout
    rev: 0.9.2
    hooks:
      - id: nbstripout
```

[examples/notebooks](../examples/notebooks/README.md) is a ready-to-copy setup: the configuration
above plus `pre-commit-hooks`, the two workflow files and a sample notebook.

Patterns are shell-style globs matched, case-sensitively, against the full path and against the
file name. `*.ipynb` matches notebooks in any directory. See
[Configuration](configuration.md#history_rewrite).

Nothing else needs configuring. The rewrite uses the same workflows, tokens and permissions as a
normal autofix.

## What happens on a pull request

### In the hooks job (read-only)

1. The hooks run on all files as usual. If they modify files, Cropshare saves the full fix as a
   patch.
2. If the configuration has `history_rewrite` and the fix touches a matching path, Cropshare
   deepens the shallow checkout until it reaches the merge base with the pull request's base
   commit.
3. It replays the pull request's commits in order. For each commit it checks the commit out in a
   separate worktree, runs the hooks (with the head commit's configuration) only on files that
   match `history_rewrite` and differ from the merge base, and records a new commit. The new commit
   has the original tree apart from those files, and the original author, committer, dates and
   message. Commits before the first one that needs cleaning keep their original hashes.
4. The rewritten commits go into the fix handed to the autofix job as a git bundle, together with a
   second patch for any fixes the rewrite does not cover: hooks other than the rewrite ones, files
   outside the patterns, or matching files the pull request does not change.

The step summary says how many commits will be rewritten and whether remaining fixes will be
committed on top.

### In the autofix job (trusted)

The autofix job treats the bundle as hostile input. Before pushing anything it checks that:

- the old head in the bundle is the commit the hooks ran on, and still the pull request's head;
- the merge base can be fetched and is an ancestor of that head, and both histories are linear;
- both histories have the same number of commits, and no more than the pull request has;
- the bundle unbundles and contains the new head;
- the first rewritten commit has the same parent as the first original commit;
- each pair of commits has identical author and committer names, emails and dates, encoding and
  message;
- every path that differs between a commit and its rewrite matches `history_rewrite` in the
  configuration at the pull request head;
- after applying the remaining-fixes patch as an autofix commit (if there is one), the final tree
  equals the original head with the full fix applied, and differs from the original head.

If every check passes, it pushes in two steps:

1. **The audit commit.** A normal push of one commit on top of the current pull request head. It
   adds `.cropshare/autofix-<first 12 characters of the head sha>.zip`, the exact fix archive the
   job applied, with the message `[cropshare] record the autofix for <sha12>`.
2. **The rewritten history**, force-pushed with
   `--force-with-lease=refs/heads/<branch>:<audit commit>`, so the push fails rather than overwrite
   commits that arrived in the meantime.

The audit commit is not part of the rewritten branch, but the pull request timeline keeps it (the
force push is shown as going from the audit commit to the new head), so the archive that produced
the rewrite stays on record. A plain fix commit has no audit commit: the fix is visible in the
commit itself.

Then, as with any autofix pushed with `GITHUB_TOKEN`, the job posts `cropshare/pre-commit` on the
new head.

If any check fails, the job logs a warning ("history rewrite rejected, adding a fix commit instead:
...") and pushes the plain fix commit instead.

## Limits and fallbacks

Every fallback below gives a plain fix commit on top of the pull request, with a warning.

| Situation | Where it is detected |
| --- | --- |
| The pull request contains merge commits, or a commit is not a linear descendant of the previous one | hooks job |
| More than 250 commits between the merge base and the head | hooks job |
| No merge base after deepening the clone 12 times, or the histories are unrelated | hooks job |
| No base commit is known (`--base-sha` empty) | hooks job |
| A hook times out on an older commit | hooks job |
| The replayed commits change paths outside `history_rewrite` | hooks job |
| Any git or file system error during the rewrite | hooks job |
| Any of the verification checks above fails, the remaining-fixes patch does not apply, or git fails while verifying | autofix job |

A hook that merely fails on an older commit, without timing out, does not stop the rewrite:
whatever it changed in the matching files is recorded in the rewritten commit. Hooks-job fallbacks
are logged as "history rewrite skipped, falling back to a plain autofix commit: ...".

Other cases:

| Situation | What happens |
| --- | --- |
| Pushes to a branch (not a pull request) | Never rewritten, and never fixed. |
| Signed commits | The rewritten commits are not signed. GPG and SSH signatures (`gpgsig` headers) are dropped. |
| `autofix_prs: false` | Nothing is pushed until someone comments `cropshare autofix`, which re-runs the check and applies the rewrite. |
| Fork pull requests | Rewritten by the fix workflow's re-run, with a push token, like any autofix to a fork. See [Tokens and security](tokens-and-security.md#fork-pull-requests). |
| The bundle makes the fix larger than 900,000 bytes encoded | Nothing is pushed; see [Troubleshooting](troubleshooting.md#the-fix-is-too-large-to-hand-over). |

With `GITHUB_TOKEN`, both pushes leave a held "action required" run, which you can leave alone.
With a push token, both pushes start a check run; the template's concurrency group cancels the run
for the audit commit when the run for the new head starts.

## What contributors need to do

Rewriting changes the commit hashes on the pull request branch. Before pushing again, contributors
need to reset their local branch to the rewritten one:

```bash
git fetch
git reset --hard @{u}
```

This discards local commits that were not pushed, so they should save any such work first (for
example on another branch). If someone pushes before resetting, their push fails as
non-fast-forward. If they push while the autofix job is running, the job's `--force-with-lease`
push fails instead and their commits are kept, on top of the audit commit; they can drop it with an
interactive rebase or leave it.

## Inspecting a rewrite

The audit commit's sha appears in the pull request timeline next to the force push. To look at the
archive it recorded:

```bash
git fetch origin <audit commit sha>
git show <audit commit sha>:.cropshare/autofix-<sha12>.zip > autofix.zip
unzip -l autofix.zip
```

The archive holds `cropshare.json`, `cropshare.patch`, `cropshare-rewrite.bundle` and, when fixes
remain, `cropshare-remaining.patch`; the format is in
[Architecture](architecture.md#the-fix-hand-over).

## Tested behaviour

The end-to-end test in the test suite runs `cropshare run` on a two-commit pull request that
commits notebook outputs, then applies the result as the autofix job does. Every pull request
commit ends up with cleaned outputs, the subjects and authors are kept, the trailing-whitespace fix
outside `*.ipynb` is committed on top, one audit commit is recorded on top of the original head,
and a `success` status is posted on the new head.
