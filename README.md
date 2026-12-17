# Cropshare hooks

Cropshare hooks runs your [pre-commit](https://pre-commit.com) hooks on every pull request and
push, pushes the fixes back to the pull request, and keeps hook revisions up to date, the way
[pre-commit.ci](https://pre-commit.ci) does. It is free and open source (MIT). Everything runs as
GitHub Actions reusable workflows, on GitHub-hosted `ubuntu-latest` by default or on **your own
runners**, selected by label or runner group.

## Features

- **Same configuration.** Your `.pre-commit-config.yaml` and its `ci:` keys, validated with
  pre-commit.ci's own schema.
- **Autofix inside the check.** Fixes for same-repository pull requests are pushed by the check
  run itself, with no second workflow and no second CI run.
- **Fork pull requests.** Fixes are pushed to forks by the fix workflow with a GitHub App or
  personal access token, when the fork allows edits from maintainers.
- **A required status.** `cropshare/pre-commit` on every checked commit and on every fix commit,
  for branch protection.
- **Comment commands.** `cropshare autofix` and `cropshare run` on a pull request.
- **Scheduled autoupdate** pull requests, weekly, monthly or quarterly.
- **Your runners.** Labels, runner groups, or GitHub-hosted runners, set once with organisation
  variables. The job that pushes can run in a separate runner group.
- **Isolation.** The job that runs hook code has a read-only token and no secrets. The job that
  pushes never runs repository code. Hooks can run in a Docker sandbox without network access.
- **History rewrite.** A Cropshare extension, `history_rewrite`, cleans files such as notebooks in
  every commit of a pull request instead of adding a fix commit on top. The exact fix is recorded
  under a hidden ref, never on a branch, a pull request comment explains the rewrite, and the record
  is deleted 30 days (`history_rewrite_record_days`) after the pull request closes;
  `history_rewrite_notice: false` turns off the record and the comment.

## Quick start

1. Copy the workflows into `.github/workflows/` and merge them to the default branch. Choose one
   option, not both.

   **Two files (default).** [`templates/cropshare.yml`](templates/cropshare.yml) checks and fixes;
   [`templates/cropshare-fix.yml`](templates/cropshare-fix.yml) handles fork fixes, comment
   commands and autoupdate.

   ```bash
   mkdir -p .github/workflows
   curl -fsSL -o .github/workflows/cropshare.yml \
     https://raw.githubusercontent.com/cropshareci/hooks/v2/templates/cropshare.yml
   curl -fsSL -o .github/workflows/cropshare-fix.yml \
     https://raw.githubusercontent.com/cropshareci/hooks/v2/templates/cropshare-fix.yml
   ```

   **One file.** [`templates/cropshare-single.yml`](templates/cropshare-single.yml) does all of it
   in one workflow, and fixes fork pull requests in a single run through `pull_request_target`.
   Every pull request event then starts two runs, one of which is skipped. Works as installed on
   private and internal repositories; on public ones GitHub blocks `pull_request_target` by default,
   so it needs an Actions policy that allows it, or use the two files instead. Private and
   internal repositories can also use
   [`templates/cropshare-single-private.yml`](templates/cropshare-single-private.yml), without
   `pull_request_target` and with one run per event. See
   [Getting started](docs/getting-started.md#option-b-one-file).

   ```bash
   mkdir -p .github/workflows
   curl -fsSL -o .github/workflows/cropshare.yml \
     https://raw.githubusercontent.com/cropshareci/hooks/v2/templates/cropshare-single.yml
   ```

2. Open a pull request. The `pre-commit` job runs the hooks and the `autofix` job pushes any fixes
   and posts the `cropshare/pre-commit` status.
3. In branch protection or a ruleset, require the status **`cropshare/pre-commit`**.

Optional: set `CROPSHARE_RUNS_ON` or `CROPSHARE_RUNNER_GROUP` to use your own runners
([Runners](docs/runners.md)), and add a GitHub App or `CROPSHARE_PUSH_TOKEN` to push fixes to
forks ([Tokens and security](docs/tokens-and-security.md)). The full walkthrough is in
[Getting started](docs/getting-started.md).

Upgrading from v1: replace both workflow files with the v2 templates. The check workflow now needs
`contents: write`, `statuses: write` and `pull-requests: read`, and receives the push token
secrets. See [Migrating from pre-commit.ci](docs/migrating-from-pre-commit-ci.md#upgrading-from-cropshare-hooks-v1).

## How it works

```text
pull_request / push
  -> cropshare.yml -> check.yml
       pre-commit job   read-only, no secrets: runs the hooks, hands the fix over as a job output
       autofix job      write access, never runs repository code: posts cropshare/pre-commit,
                        verifies the fix and pushes it to same-repository pull requests

completed fork check / cropshare comment / weekly schedule
  -> cropshare-fix.yml -> fix.yml
       fork                        post the status for a passing fork check
       fork autofix                re-run a failed fork check with write access, push to the fork
       command, comment autofix    cropshare autofix and cropshare run comments
       autoupdate                  pre-commit autoupdate pull request
```

[Architecture](docs/architecture.md) has the details.

## Documentation

| Guides | Reference |
| --- | --- |
| [Getting started](docs/getting-started.md) | [Workflows](docs/workflows.md) |
| [Migrating from pre-commit.ci](docs/migrating-from-pre-commit-ci.md) | [Runners](docs/runners.md) |
| [Configuration](docs/configuration.md) | [Tokens and security](docs/tokens-and-security.md) |
| [History rewrite](docs/history-rewrite.md) | [CLI](docs/cli.md) |
| [Comment commands](docs/comment-commands.md) | [Architecture](docs/architecture.md) |
| [Autoupdate](docs/autoupdate.md) | [Development](docs/development.md) |
| [Troubleshooting](docs/troubleshooting.md) | [Changelog](CHANGELOG.md) |
| [FAQ](docs/faq.md) | |

Examples: [examples/basic](examples/basic/.pre-commit-config.yaml) lists every `ci:` key with its
default, and [examples/notebooks](examples/notebooks/README.md) is a notebook setup using
`history_rewrite` ([examples/notebooks-single-file](examples/notebooks-single-file/README.md) is the
same with one workflow file).

## Credits

- Configuration validation uses [pre-commit-ci/pre-commit-ci-config](https://github.com/pre-commit-ci/pre-commit-ci-config) (MIT).
- The default image is [pre-commit-ci/runner-image](https://github.com/pre-commit-ci/runner-image) (MIT).
- Hooks are run by [pre-commit](https://github.com/pre-commit/pre-commit) (MIT).

Cropshare hooks is an independent project. It is not affiliated with or endorsed by pre-commit.ci
or the pre-commit project.

## License

MIT, see [LICENSE](LICENSE).

The "Cropshare" name and marks belong to their owner. The MIT license covers the code only and
grants no rights to use these names or marks.
