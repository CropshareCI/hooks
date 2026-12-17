# Development

## Setup

Requirements: [uv](https://docs.astral.sh/uv/), Python 3.11 or later (uv can install it), and git.

```sh
git clone https://github.com/cropshareci/hooks.git cropshare-hooks
cd cropshare-hooks
uv sync
uv run cropshare --help
```

`uv sync` creates `.venv` with the package in editable mode and the `dev` dependency group
(`pytest`, `pre-commit`). Dependencies are locked in `uv.lock`.

## Tests

```sh
uv run pytest -q
```

The test suite needs no network or GitHub access; the last line of the output gives the current
number of tests. Many tests create real git repositories and commits, so git needs an identity; if
you have none configured globally, set one as the CI workflow does:

```sh
git config --global user.name 'cropshare tests'
git config --global user.email 'tests@cropshare.invalid'
```

| File | Covers |
| --- | --- |
| `tests/test_core.py` | configuration parsing and validation, step outputs, the REST client, bot identity, credentials hidden in git errors |
| `tests/test_hooks.py` | `cropshare run`: pass, fixable and non-fixable failures, `skip`, timeouts, output caps, Docker argv, cache key, history rewrite and its fallbacks, running without a GitHub environment, the `fix` output and its size limit |
| `tests/test_autofix.py` | `cropshare autofix`: plain fixes, result statuses, read-only tokens, every refusal path, forks in the check run and in the fix workflow, retrigger policies, loop guard, hostile zips, base64 and metadata, rewrite verification and tampering, the parentless record under a hidden ref and `history_rewrite_notice: false` |
| `tests/test_records.py` | `cropshare notice` and `cropshare prune`: listing records and reading their trailers, one comment per record, no comment without records, expiry rules, pruning only expired records, the pull request from the `workflow_run` event, failures as warnings |
| `tests/test_commands.py` | `cropshare command`: parsing, authorisation, the autofix hand-off, re-runs found by referenced workflow, held runs skipped, failure comments; `cropshare fork`; `cropshare pull-request` |
| `tests/test_autoupdate.py` | `cropshare autoupdate`: schedules, revision diffs, pull request body, open, refresh and close |
| `tests/test_end_to_end.py` | the untrusted and trusted halves together |
| `tests/test_examples.py` | the example configurations validate; each example workflow is pinned to one commit, that commit is a release tag, and the workflow matches the templates as they were at that commit (read with `git show <commit>:templates/...`); the drop-in examples match the single-file templates' jobs, and the private variant drops only `pull_request_target` |
| `tests/fakegithub.py`, `tests/fake_github_autoupdate.py` | an in-process fake of the GitHub API and a local git server |
| `tests/fixtures_hooks/` | small local hooks (strip whitespace, clear notebook outputs, forbid TODO) used as pre-commit hooks in tests |

The end-to-end tests publish a repository with a base commit and a two-commit pull request to a
local git server, run `cropshare run` exactly as the hooks job does (shallow fetch of the head,
`--pr`, `--base-sha`, `--artifact-dir`), decode the `fix` step output, and call `autofix.apply`
as the autofix job does. One test checks that a notebook history rewrite leaves every pull request
commit with cleaned outputs, keeps subjects and authors, records one parentless commit under
`refs/cropshare/audit/pr-<N>/<old head>` and on no branch, and posts a `success` status on the new
head; the other checks a plain fix commit authored by
`github-actions[bot]`.

The CI workflow [`test.yml`](../.github/workflows/test.yml) runs the suite on pushes to `main`,
on pull requests and on demand, on Python 3.11, 3.12, 3.13 and 3.14, installing with
`pip install -e '.[hooks]' pytest`. It checks out the full history (`fetch-depth: 0`), because the
example tests read the templates at the release commit each example is pinned to and check that
commit's release tag. Run the tests from a full clone for the same reason.

## Linting workflows

```sh
uvx --from actionlint-py actionlint
uvx --from actionlint-py actionlint templates/*.yml
```

The first command checks `.github/workflows/`; the second checks the consumer templates. Both
must report nothing.

## Code style

- No code comments and no docstrings. Code explains itself through names and structure: name the
  function or constant after what it means rather than commenting it.
- Small modules with one job each (see the [module map](architecture.md#module-map)).
- The untrusted side (`hooks.py`) must not depend on GitHub: `cropshare run` has to work from a
  plain checkout.
- The trusted side must never execute repository code, and every value from the handed-over fix
  or the API is validated before use.
- Pin any new third-party action to a full commit SHA.

## Project layout

```text
.github/
  dependabot.yml           weekly updates for action pins and uv.lock
  workflows/
    check.yml              reusable workflow: hooks job and autofix job
    fix.yml                reusable workflow: fork re-runs, comment commands, autoupdate
    test.yml               this project's tests
actions/setup/action.yml   composite action installing cropshare into a venv
cropshare/                 the Python package
templates/                 workflows users copy into their repositories
examples/                  example configurations and the notebook setup
docs/                      documentation
tests/                     pytest suite
pyproject.toml, uv.lock    package metadata and locked dependencies
CHANGELOG.md               release notes
```

## Versioning and internal references

The workflows reference parts of this repository by ref: both reference the setup action
(`cropshareci/hooks/actions/setup@...`), and `fix.yml` calls `cropshareci/hooks/.github/workflows/check.yml@...`
for fork and comment re-runs. On `main` these internal references are `@main`. Each release commit
points them at its own tag, so `@vX.Y.Z`, the major tag and the release commit SHA all run the
workflows and the Python code of that release together. The templates reference the major tag
(`@v2`).

## Release process

Releases are immutable on this repository: once a release is published, its tag can never be
moved or deleted. The example uses `2.1.0`.

1. Prepare the release commit on `main`:
   - bump `version` in `pyproject.toml` and run `uv lock` so `uv.lock` records it;
   - add the release to `CHANGELOG.md`;
   - point the internal references at the new tag:

     ```sh
     sed -i \
       -e 's#cropshareci/hooks/actions/setup@main#cropshareci/hooks/actions/setup@v2.1.0#' \
       -e 's#cropshareci/hooks/.github/workflows/check.yml@main#cropshareci/hooks/.github/workflows/check.yml@v2.1.0#' \
       .github/workflows/check.yml .github/workflows/fix.yml
     grep -n 'cropshareci/hooks/' .github/workflows/check.yml .github/workflows/fix.yml
     ```

   - commit ("Release 2.1.0").
2. Push to `main` and wait for the `test` workflow to pass on that commit.
3. Publish an immutable release `v2.1.0` from the release commit:

   ```sh
   gh release create v2.1.0 --target "$(git rev-parse HEAD)" --title v2.1.0 --notes-file notes.md
   ```

4. Move the major tag to the same commit:

   ```sh
   git fetch --tags
   git tag -f v2 v2.1.0
   git push --force origin v2
   ```

5. Switch the internal references back to `@main` on `main`:

   ```sh
   sed -i \
     -e 's#cropshareci/hooks/actions/setup@v2.1.0#cropshareci/hooks/actions/setup@main#' \
     -e 's#cropshareci/hooks/.github/workflows/check.yml@v2.1.0#cropshareci/hooks/.github/workflows/check.yml@main#' \
     .github/workflows/check.yml .github/workflows/fix.yml
   git commit -am 'Point internal references back at main'
   git push
   ```

6. Re-pin the examples to the new release. Until then they stay pinned to the previous release
   commit (v2.2.0 at the time of writing), and the example tests compare them with the templates as
   they were there:
   - replace the pinned commit in every workflow under `examples/` with the new release commit;
   - copy the templates' current content into the example workflows (the two-file and single-file
     examples are copies of the templates; the drop-in examples have the same jobs with values
     written in);
   - re-add `autoupdate: true` to the `fix` job of the drop-in examples, which the v2.2.0 pin could
     not carry because that release has no `autoupdate` input;
   - run the tests and commit.

Moving the major tag changes the workflows and the Python code for every caller of `@v2` at once,
so test the release commit on the sandbox repository before step 4. Callers pinned to `@v2.0.0` or
a release commit SHA are not affected. A breaking change needs a new major version: a `v3` tag and
`@v3` references in the templates and the documentation.

To test a change before release, reference the workflows at `@main` (or a branch) and set
`cropshare-version` to the same ref (see [workflows.md](workflows.md#versioning)).

## Sandbox repository

`cropshareci/hooks-sandbox` is a private repository for testing the workflows end to end against
real GitHub. Point its copies of the templates at the ref under test, with `cropshare-version`
set to the same ref, and configure a GitHub App on it for the push-token scenarios. A second
account with a fork of it covers the fork scenarios.

Scenarios to run before a release:

| Scenario | Expected |
| --- | --- |
| Pull request with clean files | `cropshare / pre-commit` passes, `cropshare/pre-commit` is `success` |
| Pull request with trailing whitespace | fix commit by the bot from `cropshare / autofix` in the same run; a held "action required" run and a `success` status on the fix commit |
| A fix that leaves another hook failing | fix commit with a `failure` status |
| A failing hook that changes nothing | `failure` status, nothing pushed |
| Invalid configuration | the hooks job fails at "Run hooks" with result `error`; `error` status |
| `autofix_prs: false`, then a `cropshare autofix` comment | no push until the comment; reaction on the comment, then a `comment autofix` run and a fix commit |
| `cropshare run` comment | the latest check run for the head is re-run; held runs are skipped |
| Comment from a user who is not a collaborator or the author | ignored |
| `history_rewrite: ['*.ipynb']` with notebook outputs in several commits | every commit rewritten with clean notebooks, same authors, dates and messages; no extra commit on the branch; the fix archive in a parentless commit under `refs/cropshare/audit/pr-<N>/<old head>` (`git ls-remote origin 'refs/cropshare/*'`); one **cropshare fix** `notice` comment on the pull request linking it, not repeated by later runs; one held "action required" run |
| A closed pull request with a history rewrite record, then **cropshare fix** run by hand | with `history_rewrite_record_days: 0`, the `prune records` job deletes the record; records of open pull requests are kept |
| A fix over 900,000 bytes encoded | warning in the hooks job, "too large" in the autofix summary, nothing pushed |
| `retrigger: always` with the App | fix pushed as `<app-slug>[bot]`, a new check run on the fix commit |
| Fork pull request with a fixable failure and maintainer edits allowed | the fork's run reports only; a **cropshare fix** run (`fork`, `fork autofix`) checks out the fork commit without the hook cache, posts `failure` and pushes the fix with the push token |
| Fork pull request without a push token | `fork autofix` declines with the push token notice |
| `fork-autofix: false` | no fork re-run and no fork status |
| Fork pull request whose check passes | the fix workflow's `fork` job posts `success` on the fork's head; no re-run |
| Push to the default branch | status posted, nothing pushed, cache saved |
| `workflow_dispatch` of the fix workflow with outdated `rev`s | `cropshare-update-config` pushed and the update pull request opened; a run with nothing left to update closes it and deletes the branch |
| `image: ''` with `sandbox: docker` and a hook that probes the network | the hook sees no network in the run phase |
| Runner variables pointing at self-hosted labels or groups | each job lands on the expected runners, the trusted jobs on the fix group |
