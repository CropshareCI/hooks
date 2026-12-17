# Drop-in workflow for private repositories

The [drop-in workflow](../drop-in/README.md) without `pull_request_target`, for private and internal
repositories. Copy [`.github/workflows/cropshare.yml`](.github/workflows/cropshare.yml) into your
repository's `.github/workflows/`, add a `.pre-commit-config.yaml` (this folder has a starter one),
and merge both to the default branch. No repository variables are needed.

## What is different

- Every pull request event starts **one** run instead of two.
- The `check` job takes every pull request, including any from forks, through the normal
  `pull_request` trigger. There is no `fork` job.
- Fork pull requests are rare in private repositories (they need the organisation to allow forking
  private repositories). When they happen they are checked; their `cropshare/pre-commit` status is
  only posted when the repository setting "Send write tokens to workflows from fork pull requests" is
  on. Fixes are not pushed to forks automatically; a maintainer can still comment
  `cropshare autofix`, which re-runs the check from the `fix` job and pushes to the fork when a push
  token is set and the fork allows edits from maintainers.
- GitHub's default block on `pull_request_target` does not matter here, because the event is not
  used.

If the repository ever becomes public or starts taking fork pull requests, switch to the
[drop-in workflow](../drop-in/README.md) or the [two-file setup](../notebooks/README.md).

## Changing a setting

Settings work exactly as in the [drop-in workflow](../drop-in/README.md#changing-a-setting): each one
is set once in the `check` job (`&name`) and reused by the other jobs (`*name`).

## Version

The workflow references `cropshareci/hooks` at commit `cc9f70b1ec15b40e91a52c19917ca3f9ec13ebe3`, the
[v2.2.0](https://github.com/CropshareCI/hooks/releases/tag/v2.2.0) release. Replace the commit with
`v2` to follow the latest 2.x release.
