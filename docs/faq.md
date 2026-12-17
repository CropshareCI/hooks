# FAQ

## What does it cost?

Cropshare hooks itself is free and open source (MIT), for public and private repositories alike.
What you pay for is where the workflows run:

- On GitHub-hosted runners (the default), runs use your account's GitHub Actions minutes. Public
  repositories get them free; private repositories use the minutes included in your plan, then
  paid minutes.
- On your own runners, you provide and maintain the machines.

The hook environment cache counts towards your Actions cache limit. Cropshare stores no
artifacts: the fix travels between the two jobs of a check run as a job output.

## Does my code leave GitHub?

Not to any Cropshare service: there is none. Everything runs as GitHub Actions jobs in your
repository, on runners you choose, and results stay in the Actions run and in commit statuses.
During a run, the jobs talk to the GitHub API of your repository, pull the container image
(`ghcr.io/pre-commit-ci/runner-image:latest-full` by default), install the `cropshare` package and
its Python dependencies, and let pre-commit download the hook repositories and their
dependencies. Hooks themselves have network access unless you enable the Docker sandbox; see
[Runners](runners.md).

## Can I use it for a repository in another organisation?

Yes. The reusable workflows live in the public `cropshareci/hooks` repository and can be called
from a repository in any organisation or user account. With no configuration they run on
GitHub-hosted `ubuntu-latest`. If your organisation restricts which actions may run, allow
`cropshareci/*` and actions created by GitHub; see
[Getting started](getting-started.md#4-check-the-organisation-and-repository-settings).

## Does it work with private repositories?

Yes, with the same setup. Unlike pre-commit.ci, there is no separate price for private
repositories.

## Does it work with GitHub Enterprise Server?

GitHub Enterprise Server is not a documented target of this release. What the code does:

- The Python package takes the API and server addresses from `GITHUB_API_URL` and
  `GITHUB_SERVER_URL`, which the runner sets, so API calls, clones and pushes go to the server the
  workflow runs on.
- Autoupdate adds compare links for repositories hosted on that server when it uses https.
- With `cropshare-version` set, the setup action installs the package from `GITHUB_SERVER_URL`.

What it still assumes:

- The workflows reference `cropshareci/hooks` and third-party actions (`actions/checkout`,
  `actions/cache`, `actions/create-github-app-token`) by name, so the server must be able to
  resolve them.
- The default image comes from `ghcr.io`.
- Without a GitHub App, commits are attributed to `github-actions[bot]` with its github.com noreply
  address.

## What about Cropshare dci?

Not supported yet. Cropshare dci runs a repository's `.github/workflows` through its GitHub App
bridge, on Cropshare runners. Where it stands for Cropshare hooks:

| Part | On dci |
| --- | --- |
| `check.yml` | Can run once the engine enables remote reusable workflows (`--remote-reusable`). |
| Same-repository autofix | Needs no artifacts any more, so it would work once dci supports forge write-back and job outputs. Not tested. |
| Fork re-runs, comment commands, autoupdate | Cannot fire yet: dci lacks the `workflow_run` and `issue_comment` triggers and forge write-back. |
| `cropshare run` | Works from a plain checkout with no GitHub environment, so a dci-native setup can call it directly. |

See [Runners](runners.md#cropshare-dci).

## How is this related to pre-commit.ci?

It is an independent project, not affiliated with or endorsed by pre-commit.ci or the pre-commit
project. It reuses two MIT-licensed pieces from pre-commit.ci:

- [pre-commit-ci-config](https://github.com/pre-commit-ci/pre-commit-ci-config), the schema that
  validates the `ci:` section, so your configuration means the same thing in both;
- [runner-image](https://github.com/pre-commit-ci/runner-image), the default container image for
  the hooks job.

Hooks are run by [pre-commit](https://github.com/pre-commit/pre-commit). To switch from
pre-commit.ci, see [Migrating from pre-commit.ci](migrating-from-pre-commit-ci.md).

## Why does an autofix push not start a new CI run?

Same-repository fixes are pushed with the workflow's `GITHUB_TOKEN` by default, and GitHub starts no
workflow for such pushes; it records a held "action required" run instead. Cropshare posts
`cropshare/pre-commit` on the fix commit itself, based on a second hook run over the fixed files,
which saves a full run per fix. Set `retrigger: always` with a push token to get a full run on
every fix commit; see [Tokens and security](tokens-and-security.md#retriggering).

## Can I use one workflow file?

Yes, from 2.2.0. [`templates/cropshare-single.yml`](../templates/cropshare-single.yml) replaces
both `cropshare.yml` and `cropshare-fix.yml`; install one setup or the other, not both. It does
everything the two files do, and fixes fork pull requests in a single `pull_request_target` run
instead of a fork check followed by a `workflow_run`. The trade-offs: every pull request event
starts two runs, one of which has only skipped jobs, and security scanners flag
`pull_request_target` (see
[why it is safe here](tokens-and-security.md#pull_request_target-in-the-single-file-template)).

On private and internal repositories it works as installed. GitHub blocks `pull_request_target` on
public repositories by default, so there it needs an Actions policy that allows the event; without
one, use the two files, which handle forks through `workflow_run` and are not affected. See
[Getting started](getting-started.md#option-b-one-file).

For private and internal repositories there is also
[`templates/cropshare-single-private.yml`](../templates/cropshare-single-private.yml) (from the
release after v2.2.0): the single file without `pull_request_target`, with one run per pull request
event. Fork pull requests, rare in private repositories, are checked but not fixed automatically.
See [Private or internal repository](getting-started.md#private-or-internal-repository).

## We already use Renovate. Can we turn autoupdate off?

Yes, from the release after v2.2.0. Set `autoupdate: false` in the `ci:` section, or pass
`autoupdate: false` to the fix workflow, and scheduled runs no longer update the hooks. A manual
run still does, if you ever want one. Renovate updates the hook revisions in
`.pre-commit-config.yaml` once its `pre-commit` manager is enabled
(`"pre-commit": {"enabled": true}` in `renovate.json`). The weekly schedule keeps running, because
it also deletes expired history rewrite records. See
[Autoupdate](autoupdate.md#turning-autoupdate-off) and
[Configuration](configuration.md#using-renovate-or-dependabot-instead).

## Can I fix a pull request without commenting on it?

Yes, from the release after v2.2.0. Start the fix workflow by hand with the pull request number:
Actions, **cropshare fix**, Run workflow, `pull-request` (two files), or Actions, **cropshare**,
Run workflow, task `autofix` and `pull-request` (single file). It does what a `cropshare autofix`
comment does, history rewrite included. See
[Comment commands](comment-commands.md#starting-an-autofix-by-hand).

## Can it check only the files a pull request changes?

Yes, with `changed_files_only: true` in the `ci:` section. pre-commit.ci always runs
`pre-commit run --all-files`, and so does Cropshare by default. With the option, pull request
checks run on the files changed since the merge base with the base branch, and pushes on the files
changed since the commit before the push. When there is nothing to compare with, for example on a
new branch or a `workflow_dispatch` run, all files are checked.

The trade-off is that problems already on the default branch are not reported or fixed until a pull
request touches the file. See [Configuration](configuration.md#changed_files_only).

## Does a history rewrite remove notebook outputs from GitHub?

No. It cleans the pull request's branch history, so nothing merged from it contains the outputs,
but it does not erase data from GitHub: the original commits stay reachable by sha until GitHub
removes unreachable objects. Cropshare also keeps a record of each rewrite under
`refs/cropshare/audit/pr-<N>/<sha>` in the base repository, and its fix archive shows the removed
outputs as deleted lines. Anyone who can read the repository can fetch it. The fix workflow
deletes the record once the pull request has been closed for `history_rewrite_record_days` (30 by
default), and `history_rewrite_notice: false` turns the record off. Treat anything sensitive that
was pushed as leaked. See
[History rewrite](history-rewrite.md#what-the-record-exposes).

## Why is the first run slow?

pre-commit.ci keeps warm hook environments shared by all its users. Cropshare caches hook
environments per repository in the Actions cache, so the first run, and the first run after the
hook configuration changes, installs everything from scratch. Later runs restore the cache.

## Do hooks have network access?

By default, yes, as in any GitHub Actions job. To run hooks without network access, run the hooks
job on the host with the Docker sandbox (`image: ''` and `sandbox: docker`). Hook environments are
then installed with network access, and the hooks run in a container with `--network none`. See
[Runners](runners.md).

## Can it push fixes to pull requests from forks?

Yes, with a GitHub App or personal access token, and only when the pull request allows edits by
maintainers. A fork's own check run has a read-only token, so when a fork check fails, the fix
workflow re-runs the check with write access and pushes the fix. When a fork check passes, the fix
workflow posts the `cropshare/pre-commit` status for it. See
[Tokens and security](tokens-and-security.md#fork-pull-requests).
