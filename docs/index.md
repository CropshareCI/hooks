# Cropshare hooks documentation

Cropshare hooks runs your [pre-commit](https://pre-commit.com) hooks on every pull request and push,
pushes fixes back to pull requests, answers `cropshare autofix` and `cropshare run` comments, and
opens scheduled pull requests that update hook revisions. It does what
[pre-commit.ci](https://pre-commit.ci) does, as two GitHub Actions reusable workflows that you call
from your own repository. They run on GitHub-hosted `ubuntu-latest` by default, or on your own
runners selected by label or runner group. It reads the same `.pre-commit-config.yaml` and the same
`ci:` keys, and is free and open source (MIT).

The project lives at [github.com/cropshareci/hooks](https://github.com/cropshareci/hooks). The
current release is `v2.0.0`; `v2` is the moving tag for 2.x releases. Version 2 replaces the
artifact-based autofix of version 1, so v1 templates must be replaced (see
[Upgrading from v1](migrating-from-pre-commit-ci.md#upgrading-from-cropshare-hooks-v1)).

## Guides

| Page | What it covers |
| --- | --- |
| [Getting started](getting-started.md) | Set up a repository in any organisation, step by step, with two workflow files or one, and what the first run looks like. |
| [Migrating from pre-commit.ci](migrating-from-pre-commit-ci.md) | What stays the same, what changes, how to switch over, and upgrading from v1. |
| [Configuration](configuration.md) | Every `ci:` key, with its type, default and behaviour, and how validation errors appear. |
| [History rewrite](history-rewrite.md) | Cleaning files such as notebooks in every commit of a pull request, the record under a hidden ref, the pull request comment, and when records expire. |
| [Comment commands](comment-commands.md) | `cropshare autofix` and `cropshare run`: who can use them and what they do. |
| [Autoupdate](autoupdate.md) | Scheduled hook updates: schedules, the update branch, the pull request and tokens. |
| [Troubleshooting](troubleshooting.md) | Common problems, each with symptom, cause and fix. |
| [FAQ](faq.md) | Cost, privacy, other organisations, GitHub Enterprise Server, Cropshare dci, pre-commit.ci. |

## Reference

| Page | What it covers |
| --- | --- |
| [Workflows](workflows.md) | Inputs, secrets, triggers, jobs, outputs and permissions of `check.yml` and `fix.yml`, the templates including the single-file one; versioning. |
| [Runners](runners.md) | Runner variables, groups and labels, fork pull requests, container or host, the Docker sandbox. |
| [Tokens and security](tokens-and-security.md) | `GITHUB_TOKEN`, push tokens and GitHub Apps, retrigger policy, the trust model. |
| [CLI](cli.md) | The `cropshare` command and its subcommands. |
| [Architecture](architecture.md) | How the pieces fit together, the fix hand-over format and the flows. |
| [Development](development.md) | Working on Cropshare hooks itself: tests, releases, trying unreleased changes. |

## Elsewhere in the repository

- [README](../README.md): the project overview and quick start.
- [CHANGELOG](../CHANGELOG.md): release notes.
- [templates/](../templates/): the workflow files you copy into your repository: two, or the
  single-file alternative and its private-repository variant.
- [examples/basic](../examples/basic/.pre-commit-config.yaml): a configuration listing every `ci:` key with its default.
- [examples/notebooks](../examples/notebooks/README.md): a ready-to-copy notebook setup using `history_rewrite`.
- [examples/notebooks-single-file](../examples/notebooks-single-file/README.md): the same notebook
  setup with the single-file workflow.
