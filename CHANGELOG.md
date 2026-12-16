# Changelog

Releases are published as immutable GitHub releases: a `vX.Y.Z` tag never moves. The major tag
`vX` follows the latest `vX.Y.Z`.

## 1.0.1 (2026-12-16)

Documentation and examples only; the workflows and the `cropshare` package behave as in 1.0.0.

- Full documentation under [`docs/`](docs/index.md): getting started, migrating from pre-commit.ci,
  configuration, history rewrite, comment commands, autoupdate, troubleshooting and FAQ guides, plus
  workflow, runner, CLI, tokens and security, architecture and development references.
- [`examples/notebooks/`](examples/notebooks/README.md) is now a complete, ready-to-copy notebook
  setup: workflows, nbstripout with `history_rewrite`, and a sample notebook stored without outputs.
- Tests check that the example configurations validate and that the example workflows match the
  templates.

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
