# Runners

By default every Cropshare hooks job runs on GitHub-hosted `ubuntu-latest`, so a repository in any
organisation works without configuration. You can send the jobs to your own runners by runner
group, by labels, or both, with organisation or repository variables and no edits to the
templates.

## Two kinds of job

| Kind | Jobs | Runs repository code | Selected by |
| --- | --- | --- | --- |
| Hooks job | `pre-commit` in `check.yml`, including the re-runs started by the fix workflow | yes, read-only, no secrets | `runs-on`, `runner-group`, `runner-labels` |
| Trusted jobs | `autofix` in `check.yml`; `fork`, `command` and `autoupdate` in `fix.yml` | no, but they hold write tokens and secrets | `fix-runs-on`, `fix-runner-group`, `fix-runner-labels` |

Both `check.yml` and `fix.yml` take all six inputs. In `fix.yml`, the hooks-job inputs apply to the
`pre-commit` job of the `check.yml` re-runs for fork fixes and `cropshare autofix` comments.

## Choosing runners

There are two ways to select runners, and they can be mixed:

- **Runner group inputs**: `runner-group` and `runner-labels` for the hooks job,
  `fix-runner-group` and `fix-runner-labels` for the trusted jobs. The templates fill them from the
  variables `CROPSHARE_RUNNER_GROUP`, `CROPSHARE_RUNNER_LABELS`, `CROPSHARE_FIX_RUNNER_GROUP` and
  `CROPSHARE_FIX_RUNNER_LABELS`.
- **JSON `runs-on`**: `runs-on` for the hooks job and `fix-runs-on` for the trusted jobs, a JSON
  string used as `runs-on: ${{ fromJSON(...) }}`. The templates fill them from `CROPSHARE_RUNS_ON`
  and `CROPSHARE_FIX_RUNS_ON`.

Precedence for each kind of job, highest first:

1. a runner group (input or variable);
2. the JSON `runs-on` (input or variable), which also accepts the `{"group": ...}` object;
3. the default, `"ubuntu-latest"`.

### Runner group and labels

When the group input is not empty, the job runs on

```yaml
runs-on:
  group: <runner-group>
  labels: <runner-labels>
```

and the JSON `runs-on` input is ignored. `labels` is left out when the labels input is empty. The
labels input takes either one label (`linux`) or a JSON list (`["linux","x64"]`); a value starting
with `[` is read as a JSON list. These are plain strings, so a group name needs no JSON quoting.

### JSON `runs-on` forms

| `CROPSHARE_RUNS_ON` value | Selects |
| --- | --- |
| `"ubuntu-latest"` | a GitHub-hosted runner (the default) |
| `"self-hosted"` | any runner with that label |
| `["self-hosted","linux","x64"]` | runners with all of these labels |
| `{"group":"cropshare"}` | any runner in the runner group |
| `{"group":"cropshare","labels":["linux"]}` | runners in the group with these labels |

The value must be valid JSON: a single label needs its double quotes (`"self-hosted"`, not
`self-hosted`), otherwise `fromJSON` fails and the workflow does not start.

## Organisation and repository variables

Set these under Settings, Secrets and variables, Actions, Variables, on the organisation to point
every repository at your runners at once, or on one repository. A repository variable overrides
an organisation variable of the same name.

| Variable | Used for |
| --- | --- |
| `CROPSHARE_RUNNER_GROUP` | Runner group for the hooks job. Also for the trusted jobs, unless `CROPSHARE_FIX_RUNNER_GROUP` or `CROPSHARE_FIX_RUNS_ON` is set. |
| `CROPSHARE_RUNNER_LABELS` | Labels within the runner group for the hooks job. Also for the trusted jobs, unless `CROPSHARE_FIX_RUNNER_LABELS` or `CROPSHARE_FIX_RUNS_ON` is set. |
| `CROPSHARE_RUNS_ON` | JSON runner selection for the hooks job when no group is set. Also for the trusted jobs when neither a fix group nor `CROPSHARE_FIX_RUNS_ON` applies. |
| `CROPSHARE_FIX_RUNNER_GROUP` | Runner group for the trusted jobs. Highest precedence for them. |
| `CROPSHARE_FIX_RUNNER_LABELS` | Labels within the fix runner group. |
| `CROPSHARE_FIX_RUNS_ON` | JSON runner selection for the trusted jobs when `CROPSHARE_FIX_RUNNER_GROUP` is not set. Setting it also stops the trusted jobs from following `CROPSHARE_RUNNER_GROUP` and `CROPSHARE_RUNNER_LABELS`. |
| `CROPSHARE_FORK_AUTOFIX` | [Single-file template](workflows.md#cropshare-singleyml-one-file) only, not a runner setting: `false` makes its `fork` job check fork pull requests and post the status without pushing fixes (`push-fixes: false`). See [Fork pull requests](#fork-pull-requests). |

All the templates resolve them the same way:

```yaml
runs-on: ${{ vars.CROPSHARE_RUNS_ON || '"ubuntu-latest"' }}
runner-group: ${{ vars.CROPSHARE_RUNNER_GROUP }}
runner-labels: ${{ vars.CROPSHARE_RUNNER_LABELS }}
fix-runs-on: ${{ vars.CROPSHARE_FIX_RUNS_ON || vars.CROPSHARE_RUNS_ON || '"ubuntu-latest"' }}
fix-runner-group: ${{ vars.CROPSHARE_FIX_RUNNER_GROUP || (vars.CROPSHARE_FIX_RUNS_ON == '' && vars.CROPSHARE_RUNNER_GROUP || '') }}
fix-runner-labels: ${{ vars.CROPSHARE_FIX_RUNNER_LABELS || (vars.CROPSHARE_FIX_RUNS_ON == '' && vars.CROPSHARE_RUNNER_LABELS || '') }}
```

The trusted jobs use their own group when one is set; otherwise they follow the hooks job's group,
unless `CROPSHARE_FIX_RUNS_ON` is set. Group and labels resolve independently, so with
`CROPSHARE_FIX_RUNNER_GROUP` set and no `CROPSHARE_FIX_RUNNER_LABELS`, the trusted jobs inherit
`CROPSHARE_RUNNER_LABELS` (unless `CROPSHARE_FIX_RUNS_ON` is set). Set
`CROPSHARE_FIX_RUNNER_LABELS` too if the trusted group's runners carry different labels.

Examples:

| Goal | Variables |
| --- | --- |
| Everything on GitHub-hosted runners | none |
| Everything in one group | `CROPSHARE_RUNNER_GROUP` = `cropshare` |
| Hooks in one group, trusted jobs in another (recommended) | `CROPSHARE_RUNNER_GROUP` = `cropshare`, `CROPSHARE_FIX_RUNNER_GROUP` = `cropshare-trusted` |
| Labelled runners in a group | `CROPSHARE_RUNNER_GROUP` = `cropshare`, `CROPSHARE_RUNNER_LABELS` = `["linux","x64"]` |
| Self-hosted by label, trusted jobs on GitHub-hosted | `CROPSHARE_RUNS_ON` = `["self-hosted","linux"]`, `CROPSHARE_FIX_RUNS_ON` = `"ubuntu-latest"` |

Runner groups must allow the repository, and public repositories also need the group's "Allow
public repositories" setting. Otherwise the job waits for a runner that never comes.

## Fork pull requests

Fork pull requests run in two places, which see different variables:

| Run | Started by | Variables | Hooks job runs on | Trusted job runs on |
| --- | --- | --- | --- | --- |
| The fork's own check run | `pull_request` from the fork | none | the `cropshare.yml` fallback, `"ubuntu-latest"` | the same fallback |
| The fix workflow's re-run of a failed fork check | `workflow_run`, from your default branch | yours | your hooks-job runners | your trusted runners |

So with runner variables set, a failed fork check's code runs again on your own runners in the
re-run (read-only, with no secrets). A `cropshare autofix` comment on a fork pull request does the
same. If fork code must never reach your runners, pin the re-runs to GitHub-hosted runners in your
copy of `cropshare-fix.yml`:

```yaml
    with:
      runs-on: '"ubuntu-latest"'
      runner-group: ''
      runner-labels: ''
```

Keep the `fix-*` lines and `secrets:` as they are. To turn the automatic fork re-runs off
entirely, set `fork-autofix: false` there instead (see
[workflows.md](workflows.md#cropshare-fixyml-fix)). To send the fork's own check to your runners
instead, replace the fallback in your copy of `cropshare.yml`, for example:

```yaml
    with:
      runs-on: ${{ vars.CROPSHARE_RUNS_ON || '{"group":"cropshare-forks"}' }}
      runner-group: ${{ vars.CROPSHARE_RUNNER_GROUP }}
      runner-labels: ${{ vars.CROPSHARE_RUNNER_LABELS }}
```

Use ephemeral runners for any group that runs fork code, and consider requiring approval for
workflows from outside contributors (see
[tokens-and-security.md](tokens-and-security.md#self-hosted-runners)).

### With the single-file template

The [single-file template](workflows.md#cropshare-singleyml-one-file) checks fork pull requests in
its `fork` job, on `pull_request_target`. That run comes from your default branch in the context of
your repository, so unlike a fork's `pull_request` run it does receive your configuration
variables:

| Run | Started by | Variables | Hooks job runs on | Trusted job runs on |
| --- | --- | --- | --- | --- |
| The `fork` job | `pull_request_target` | yours | your hooks-job runners | your trusted runners |
| A fork's `pull_request` run | `pull_request` from the fork | none | (every job is skipped) | |

So with runner variables set, fork code runs on your own runners straight away (read-only, with no
secrets), not only after a failed check. To keep it on GitHub-hosted runners, replace the
`runs-on`, `runner-group` and `runner-labels` lines of the `fork` job in your copy, as shown above.

`CROPSHARE_FORK_AUTOFIX` is read with the other variables, which works because the `fork` job runs
on `pull_request_target`. Set to `false`, the `fork` job still checks fork pull requests and posts
`cropshare/pre-commit`, but passes `push-fixes: false`, so nothing is pushed. The fork's code still
runs, read-only, on the runners the variables select. To keep fork code out of
`pull_request_target` runs altogether, use the two-file setup with `fork-autofix: false`.

## Container or host

The hooks job runs in the container image given by `image`
(`ghcr.io/pre-commit-ci/runner-image:latest-full` by default) through
`container: ${{ inputs.image }}`; an empty string runs it on the runner host. The trusted jobs
always run on the host. Details are in [workflows.md](workflows.md#container-or-host).

When the hooks job runs in a container as root on a persistent self-hosted runner, its last step
gives the workspace back to the runner's user so later jobs can clean it.

## Docker sandbox

`sandbox: docker` runs the hooks in throwaway containers from `sandbox-image`, with no network
while the hooks run. It needs Docker on the runner host, so combine it with `image: ''`:

```yaml
jobs:
  cropshare:
    uses: cropshareci/hooks/.github/workflows/check.yml@v2
    with:
      image: ''
      sandbox: docker
```

Keep the template's other `with:` and `secrets:` lines, and set `check-image: ''` and
`sandbox: docker` in `cropshare-fix.yml` as well so re-runs use the sandbox too.

The run happens in two phases.

| | Install phase (`pre-commit install-hooks`) | Run phase (`pre-commit run`) |
| --- | --- | --- |
| Network | yes (downloads hook repositories and packages) | `--network none` |
| Working directory | a scratch directory holding only a `git init`ed copy of `.pre-commit-config.yaml` | the checkout, mounted read-write at its own absolute path |
| Hook cache (`/cropshare-cache`) | read-write | read-only |
| User | `--user <runner uid>:<gid>` | same |
| Capabilities | `--cap-drop ALL` | same |
| Privilege escalation | `--security-opt no-new-privileges` | same |
| Environment | `HOME=/tmp`, `PRE_COMMIT_HOME=/cropshare-cache`, `safe.directory=*` through `GIT_CONFIG_*` | same, plus `SKIP` |

Hook installers run code from the hook repositories the pull request chose, so the install phase
is locked down too, and it never sees the checkout. In the run phase the hooks can change the
checkout (that is how fixes are made) but cannot reach the network. Each container gets a random
name (`cropshare-<hex>`) and is killed by name on timeout.

On the host, the cache directory is a subdirectory of `PRE_COMMIT_HOME` named after a SHA-256 of
the configuration's `repos` and `default_language_version`, so configurations that differ only in
other keys share environments.

Without the sandbox (`sandbox: none`, the default) hooks run in the job environment with network
access, as in any GitHub Actions job.

## Requirements for self-hosted runners

| Job | Requirements |
| --- | --- |
| Hooks job, default `image` | Linux runner with Docker able to run Linux containers (container jobs need it). The image provides Python, `pre-commit`, git and common toolchains. |
| Hooks job, `image: ''` | `bash`, `python3` with `venv` or `virtualenv`, `git`, and the toolchains your hooks need (Node, Go, Ruby and so on, depending on `language:`). |
| Hooks job, `sandbox: docker` | As for `image: ''`, plus the Docker CLI and a daemon the runner user may use. |
| Trusted jobs (always on the host) | `bash`, `python3` with `venv` or `virtualenv`, `git`. Docker if `autoupdate-sandbox: docker`. |
| All jobs | Outbound access to GitHub (API, git, the Actions cache) and to PyPI (the setup action installs `cropshare`'s dependencies, plus `pre-commit` when none is on `PATH`). With `cropshare-version` set, the package itself is installed from GitHub with git. |

GitHub-hosted runners meet all of these.

Recommendations:

- Ephemeral runners (one job per runner) for the hooks job, especially for repositories that
  accept outside contributions.
- A separate group for the trusted jobs, set with `CROPSHARE_FIX_RUNNER_GROUP`, ideally also
  ephemeral, so a runner that executed pull request code never holds write tokens or secrets.
- `sandbox: docker` where hooks should not have network access.

See [tokens-and-security.md](tokens-and-security.md#self-hosted-runners).

## Cropshare dci

Cropshare dci runs a repository's `.github/workflows` through its GitHub App bridge, on Cropshare
runners rather than GitHub Actions self-hosted runners. Point `CROPSHARE_RUNS_ON` at labels the
pool resolves, for example `["self-hosted","linux","x64"]`.

| Part | State on dci |
| --- | --- |
| `check.yml` | Can run once the engine enables remote reusable workflows with `--remote-reusable`, which `uses: cropshareci/hooks/...@v2` needs. |
| Same-repository autofix | The fix no longer travels as an artifact, so it would work on dci once dci supports forge write-back and job outputs. Not tested. |
| Fork re-runs, comment commands, autoupdate | Cannot fire yet: dci has no `workflow_run` or `issue_comment` triggers and no forge write-back. |
| `cropshare run` | Works from a plain checkout either way (see [cli.md](cli.md#running-cropshare-run-locally-or-outside-github)). |
