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

`*.ipynb` matches notebooks in any directory. To narrow that down, see
[Choosing which notebooks](#choosing-which-notebooks).

Nothing else needs configuring. The rewrite uses the same workflows, tokens and permissions as a
normal autofix. The comment that explains a rewrite and the expiry of its record come from the fix
workflow, `cropshare-fix.yml`, so keep that installed.

## Choosing which notebooks

Two settings decide what happens to a notebook, and they do different jobs:

- the hook's own `files:`, `exclude:` and `types:` decide whether a notebook is stripped at all;
- `history_rewrite` decides how a fix to a stripped notebook reaches the pull request: in every
  commit (matching paths), or in the fix commit on top (everything else).

### `history_rewrite` patterns

Patterns are shell-style globs (Python's `fnmatch`), matched case-sensitively against the full
path from the repository root and against the file name alone. `*` also matches `/`, so a `*`
reaches into subfolders too.

| Pattern | Matches |
| --- | --- |
| `notebooks/report.ipynb` | That one file. |
| `analysis.ipynb` | A file named `analysis.ipynb` in any folder. |
| `notebooks/*` | Every file under the top-level `notebooks/` folder, including subfolders, and not only notebooks. |
| `research/*.ipynb` | Every notebook under `research/`, including `research/2024/a.ipynb`. |
| `'*.ipynb'` | Every notebook in the repository. |

Quote patterns that start with `*` in YAML, as in `history_rewrite: ['*.ipynb']`; an unquoted
leading `*` is read as a YAML alias. Several patterns can be combined:

```yaml
ci:
  history_rewrite: ['research/*.ipynb', 'notebooks/report.ipynb']
```

### Limiting which notebooks are stripped

To keep some notebooks' outputs, for example published ones, limit the hook itself with
`files:` and `exclude:`. These are pre-commit's own options: Python regular expressions searched in
the path, not globs.

```yaml
ci:
  history_rewrite: ['*.ipynb']

repos:
  - repo: https://github.com/kynan/nbstripout
    rev: 0.9.2
    hooks:
      - id: nbstripout
        files: ^(notebooks|research)/
        exclude: ^notebooks/published/
```

`history_rewrite` never widens what a hook runs on: the rewrite runs the same hooks, with the same
`files:`, `exclude:` and `types:`, on the matching files of each commit. Every hook takes part, not
only nbstripout, so a whitespace fix to a matching notebook is rewritten into the commits as well.

### Notebooks outside the patterns

A notebook that the hook strips but that no `history_rewrite` pattern matches is not rewritten. Its
fix goes into the separate fix commit (with `autofix_commit_msg`) on top of the rewritten history,
together with the other hooks' fixes, so its outputs stay in the pull request's earlier commits.

### Notebooks the pull request does not change

The rewrite only touches matching notebooks that the pull request changed relative to the merge
base. A notebook the pull request does not touch is never rewritten, in any commit.

By default the check still runs every hook on all files. If a notebook with outputs is already on
the base branch, the hook strips it in the next pull request that is checked, even one that does
not touch it, and that fix lands in the fix commit on top, outside the rewrite. To avoid this,
either strip the notebooks on the base branch once, or set
[`changed_files_only: true`](configuration.md#changed_files_only) so the check only looks at files
the pull request changed:

```yaml
ci:
  history_rewrite: ['*.ipynb']
  changed_files_only: true
```

## What happens on a pull request

### In the hooks job (read-only)

1. The hooks run on all files as usual, or only on the files changed since the merge base with
   [`changed_files_only`](configuration.md#changed_files_only). If they modify files, Cropshare
   saves the full fix as a patch.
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

If every check passes, it records the fix and pushes the rewrite:

1. **The record.** The job builds one commit with no parent, authored and committed by the bot,
   whose tree holds only `.cropshare/autofix-<first 12 characters of the original head sha>.zip`,
   the exact fix archive the job applied. Its message is
   `[cropshare] record the history rewrite of #<N>`, followed by the trailers
   `Cropshare-Pull-Request`, `Cropshare-Old-Head`, `Cropshare-New-Head` and `Cropshare-Commits`. It
   pushes that commit with `GITHUB_TOKEN` and `--force` to the hidden ref
   `refs/cropshare/audit/pr-<N>/<original head sha>` in the base repository, never to a branch. If
   that push fails, the job logs a warning ("could not record the fix archive under
   refs/cropshare/audit: ...") and carries on.
2. **The rewritten history**, force-pushed with
   `--force-with-lease=refs/heads/<branch>:<original head>`. The lease is on the head the hooks
   ran on, so the push fails rather than overwrite commits that arrived in the meantime, and since
   the record never goes to the branch, a failed or racing push cannot leave it there.

Because the record has no parent, it does not keep the original commits reachable. It does still
hold what the rewrite removed: `cropshare.patch` in the archive shows the removed notebook outputs
as deleted lines. See [What the record exposes](#what-the-record-exposes).

Then, as with any autofix pushed with `GITHUB_TOKEN`, the job posts `cropshare/pre-commit` on the
new head.

If any check fails, the job logs a warning ("history rewrite rejected, adding a fix commit instead:
...") and pushes the plain fix commit instead.

### In the fix workflow

The fix workflow (`cropshare-fix.yml`) explains the rewrite on the pull request and later deletes
the record:

- **The notice.** The `notice` job runs `cropshare notice --pr <N>` after a pull request check that
  concluded `failure` (a rewrite only follows a failed check), for same-repository and fork pull
  requests alike, and after the re-run started by a `cropshare autofix` comment. For each record of
  the pull request that has no comment yet, it posts one pull request comment with the heads before
  and after, the number of rewritten commits, links to the record commit and to the archive in it,
  the ref, how long the record is kept, how to
  [reset a local checkout](#what-contributors-need-to-do), and a reminder that the rewrite does not
  erase data from GitHub. A hidden marker, `<!-- cropshare-rewrite-record <sha> -->`, keeps it from
  posting the same comment twice. The job needs `pull-requests: write`, which the fix template
  already grants. If the comment cannot be posted, it logs a warning ("could not post the history
  rewrite notice: ...") and succeeds.
- **Expiry.** The `prune` job (display name `prune records`) runs `cropshare prune` on the fix
  workflow's schedule (weekly in the template) and on manual runs that are not a
  [manual autofix](comment-commands.md#starting-an-autofix-by-hand). It deletes the records of pull
  requests that have been closed or merged for at least
  [`history_rewrite_record_days`](configuration.md#history_rewrite_record_days) days (default 30,
  read from the default branch's configuration), and the records of pull requests that no longer
  exist. Records of open pull requests are kept. With `0`, a record is deleted by the first run
  after the pull request closes.

`history_rewrite_notice: false` in the `ci:` section turns off both the record and the comment;
the rewrite itself still happens. See [Configuration](configuration.md#history_rewrite_notice). A
plain fix commit has neither: the fix is visible in the commit itself.

### Cleaning a pull request on demand

A rewrite normally follows a failed check. To clean a pull request's notebooks now, for example
with `autofix_prs: false` or after changing `history_rewrite`, comment `cropshare autofix` on it,
or, from the release after v2.2.0, start the fix workflow by hand with the pull request number
(Actions, **cropshare fix**, Run workflow, `pull-request`; with the single file, task `autofix`).
Both re-run the check with autofix forced, rewrite the history when the patterns match, and post the
notice. See [Comment commands](comment-commands.md#starting-an-autofix-by-hand).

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
| Fork pull requests | Rewritten by the fix workflow's re-run, with a push token, like any autofix to a fork. The record still goes to the base repository. See [Tokens and security](tokens-and-security.md#fork-pull-requests). |
| The bundle makes the fix larger than 900,000 bytes encoded | Nothing is pushed; see [Troubleshooting](troubleshooting.md#the-fix-is-too-large-to-hand-over). |

With `GITHUB_TOKEN`, the rewrite leaves one held "action required" run, for the new head, which
you can leave alone. With a push token, it starts one check run for the new head. The record goes
to a hidden ref, not a branch, so it starts no run and leaves no held run.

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
push fails instead and nothing on the branch changes: their commits are kept, and no archive commit
is added. The record for the original head may still be left under the hidden ref, until it
expires.

The [notice](#in-the-fix-workflow) comment on the pull request repeats these commands.

## Inspecting a rewrite

The notice comment on the pull request links the record commit and the archive in it; follow the
archive link to download it from GitHub. With git, fetch the hidden ref named in the comment:

```bash
git fetch origin refs/cropshare/audit/pr-<N>/<original head sha>
git show FETCH_HEAD:.cropshare/autofix-<sha12>.zip > autofix.zip
unzip -l autofix.zip
```

`<N>` is the pull request number, `<original head sha>` the full sha of the head before the rewrite,
and `<sha12>` its first 12 characters. Hidden refs are not fetched by a normal `git fetch` or shown
as branches. `git log -1 FETCH_HEAD` shows the record's trailers: the pull request, the heads before
and after, and the number of rewritten commits. To list every recorded rewrite:

```bash
git ls-remote origin 'refs/cropshare/*'
```

Records expire on their own (see [In the fix workflow](#in-the-fix-workflow)). To remove one
earlier (this needs write access to the repository):

```bash
git push origin --delete refs/cropshare/audit/pr-<N>/<original head sha>
```

The archive holds `cropshare.json`, `cropshare.patch`, `cropshare-rewrite.bundle` and, when fixes
remain, `cropshare-remaining.patch`; the format is in
[Architecture](architecture.md#the-fix-hand-over).

### What the record exposes

The hidden ref lives in the base repository, also for pull requests from forks. Anyone with read
access to the repository can list it with `git ls-remote`, fetch it, or open the record commit's
URL; for a public repository that is everyone.

The record has no parent, so it does not keep the original commits reachable. But the archive's
`cropshare.patch` is the fix as a diff against the original head, so for a notebook rewrite it
contains the removed outputs as deleted lines. Until the record expires or is deleted, it holds
what the rewrite removed.

The rewrite cleans the branch history; it does not erase data from GitHub. The original commits
were on GitHub before the hooks ran, and they stay reachable by sha until GitHub removes
unreachable objects. GitHub may also keep the record's objects for a while after the ref is
deleted. If outputs contained something that must not be public, such as a credential, treat it as
leaked.

## Tested behaviour

The end-to-end test in the test suite runs `cropshare run` on a two-commit pull request that
commits notebook outputs, then applies the result as the autofix job does. Every pull request
commit ends up with cleaned outputs, the subjects and authors are kept, the trailing-whitespace fix
outside `*.ipynb` is committed on top, one parentless record commit is stored under
`refs/cropshare/audit/pr-<N>/<original head sha>` and on no branch, and a `success` status is
posted on the new head. Separate tests cover the notice comment (posted once per record) and
pruning (only expired records are deleted).
