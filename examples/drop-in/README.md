# Drop-in workflow

One workflow file with every setting written into it: no repository or organisation variables to
set. Copy [`.github/workflows/cropshare.yml`](.github/workflows/cropshare.yml) into your repository's
`.github/workflows/`, add a `.pre-commit-config.yaml` (this folder has a starter one), and merge both
to the default branch.

It is the [single-file setup](../../docs/getting-started.md) with values instead of variables. On a
**public** repository, allow `pull_request_target` in an Actions policy first (Settings → Actions →
Policies), or fork pull requests will not be checked; private and internal repositories need nothing
extra.

## Changing a setting

Each setting appears once, in the `check` job, and is reused by the other jobs through a YAML anchor
(`&name` where it is set, `*name` where it is reused). Change the value next to the `&name` and every
job follows.

| Setting | In the file | Other values you can use |
| --- | --- | --- |
| Runner for the hooks | `runs-on: &runs-on '"ubuntu-latest"'` | `'"self-hosted"'`, `'["self-hosted","linux","x64"]'`, `'{"group":"cropshare","labels":["linux"]}'` |
| Runner group for the hooks | `runner-group: &runner-group ''` | `cropshare` (takes precedence over `runs-on`) |
| Labels within that group | `runner-labels: &runner-labels ''` | `linux`, `'["linux","x64"]'` |
| Runner for the jobs that push | `fix-runs-on: &fix-runs-on '"ubuntu-latest"'` | as for `runs-on`, ideally a separate group of ephemeral runners |
| Runner group for the jobs that push | `fix-runner-group: &fix-runner-group ''` | `cropshare-trusted` |
| Labels within that group | `fix-runner-labels: &fix-runner-labels ''` | `linux` |
| Container for the hooks | `image: &image ghcr.io/pre-commit-ci/runner-image:latest-full` | `''` runs on the runner host (only on disposable runners) |
| Network-isolated hooks | `sandbox: &sandbox none` | `docker` (needs Docker on the host and `image: ''`) |
| Image for that sandbox | `sandbox-image: &sandbox-image ghcr.io/pre-commit-ci/runner-image:latest-full` | any image with `pre-commit` and your languages |
| Time to install hook environments | `install-timeout: &install-timeout 900` | seconds, for example `1800` |
| Time to run the hooks | `run-timeout: &run-timeout 900` | seconds |
| How fixes to same-repository pull requests are pushed | `retrigger: &retrigger never` | `always` (push with the token below so CI runs again) |
| Push fixes to fork pull requests | `push-fixes: true` in the `fork` job | `false` (still check forks and post their status) |
| Autoupdate pull requests | `autoupdate: true` in the `fix` job | `false` when Renovate or Dependabot updates your hook revisions: scheduled runs stop, manual runs still update (or set `autoupdate: false` under `ci:` in `.pre-commit-config.yaml`) |
| Fix a pull request now | Actions → cropshare → Run workflow, task `autofix`, `pull-request` number | the same as commenting `cropshare autofix` |
| Weekly autoupdate time | `cron: '17 6 * * 1'` | any cron expression, in UTC (it also runs the clean-up of old history rewrite records) |
| Branches checked on push | `branches: [main, master]` | your default branch |

The `ci:` section of `.pre-commit-config.yaml` (autofix, autoupdate schedule, skipped hooks,
`history_rewrite` for notebooks, `changed_files_only` and so on) is described in
[configuration](../../docs/configuration.md).

## Secrets

The file passes three repository or organisation secrets. All are optional, and an unset secret is
simply empty:

| Secret | Needed for |
| --- | --- |
| `CROPSHARE_PUSH_TOKEN` | pushing fixes to fork pull requests, `retrigger: always`, autoupdate pull requests that run CI |
| `CROPSHARE_APP_CLIENT_ID`, `CROPSHARE_APP_PRIVATE_KEY` | the same, using a GitHub App instead of a personal access token |

See [tokens and security](../../docs/tokens-and-security.md).

## Version

The workflow references `cropshareci/hooks` at commit `6731cced98f8865ec46ba0bf3b8a224e4d235335`, the
[v2.3.0](https://github.com/CropshareCI/hooks/releases/tag/v2.3.0) release, so a copy always
runs exactly that code. Dependabot bumps the pin in this repository when a new release comes out;
in your own repository, either let Dependabot do the same or replace the commit with `v2` to follow
the latest 2.x release.
