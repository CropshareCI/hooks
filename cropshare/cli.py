from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Sequence

from cropshare import config
from cropshare import ghactions


def _config(args: argparse.Namespace) -> int:
    try:
        ci, _ = config.load(args.path)
    except config.ConfigError as e:
        ghactions.error(str(e))
        return 1
    ghactions.set_output("autofix_prs", ci.autofix_prs)
    ghactions.set_output("autofix_commit_msg", ci.autofix_commit_msg)
    ghactions.set_output("autoupdate_branch", ci.autoupdate_branch)
    ghactions.set_output("autoupdate_commit_msg", ci.autoupdate_commit_msg)
    ghactions.set_output("autoupdate_schedule", ci.autoupdate_schedule)
    ghactions.set_output("skip", ci.skip_env)
    ghactions.set_output("submodules", ci.submodules)
    ghactions.set_output("history_rewrite", ",".join(ci.history_rewrite))
    print(f"{args.path}: ok")
    return 0


def _lazy(module: str) -> object:
    def handler(args: argparse.Namespace) -> int:
        return importlib.import_module(f"cropshare.{module}").main(args)

    return handler


def _lazy_function(module: str, function: str) -> object:
    def handler(args: argparse.Namespace) -> int:
        return getattr(importlib.import_module(f"cropshare.{module}"), function)(args)

    return handler


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cropshare")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("config", help="validate .pre-commit-config.yaml and export ci settings as step outputs")
    p.add_argument("--path", default=config.CONFIG_FILE)
    p.set_defaults(func=_config)

    p = sub.add_parser("run", help="install and run the hooks in the current checkout")
    p.add_argument("--sandbox", choices=("none", "docker"), default="none")
    p.add_argument("--image", default="ghcr.io/pre-commit-ci/runner-image:latest-full")
    p.add_argument("--docker", default="docker")
    p.add_argument("--artifact-dir", default="")
    p.add_argument("--pr", type=int, default=0)
    p.add_argument("--base-sha", default="")
    p.add_argument("--install-timeout", type=int, default=900)
    p.add_argument("--run-timeout", type=int, default=900)
    p.set_defaults(func=_lazy("hooks"))

    p = sub.add_parser("autofix", help="trusted: post the check status and push the fix handed over by `cropshare run`")
    p.add_argument("--expected-sha", required=True)
    p.add_argument("--pr", type=int, default=0)
    p.add_argument("--result", default="")
    p.add_argument("--force", action="store_true")
    p.add_argument("--fix-env", default="CROPSHARE_FIX")
    p.add_argument("--app-slug", default="")
    p.add_argument("--push-token-env", default="CROPSHARE_PUSH_TOKEN")
    p.add_argument("--retrigger", choices=("never", "always"), default="never")
    p.add_argument("--run-url", default="")
    p.add_argument("--report-only", action="store_true")
    p.set_defaults(func=_lazy("autofix"))

    p = sub.add_parser("autoupdate", help="trusted: run pre-commit autoupdate and open or refresh the update pull request")
    p.add_argument("--force", action="store_true")
    p.add_argument("--app-slug", default="")
    p.add_argument("--sandbox", choices=("none", "docker"), default="none")
    p.add_argument("--image", default="ghcr.io/pre-commit-ci/runner-image:latest-full")
    p.add_argument("--docker", default="docker")
    p.add_argument("--timeout", type=int, default=900)
    p.set_defaults(func=_lazy("autoupdate"))

    p = sub.add_parser("fork", help="trusted: find the open fork pull request whose check failed, for a re-run with write access")
    p.set_defaults(func=_lazy_function("commands", "fork_main"))

    p = sub.add_parser("pull-request", help="trusted: resolve an open pull request for a manually started autofix")
    p.add_argument("--pr", type=int, default=0)
    p.set_defaults(func=_lazy_function("commands", "pull_request_main"))

    p = sub.add_parser("notice", help="trusted: comment on a pull request about its recorded history rewrites")
    p.add_argument("--pr", type=int, default=0)
    p.set_defaults(func=_lazy_function("records", "notice_main"))

    p = sub.add_parser("prune", help="trusted: delete history rewrite records of pull requests closed long enough ago")
    p.set_defaults(func=_lazy_function("records", "prune_main"))

    p = sub.add_parser("command", help="trusted: handle a `cropshare autofix` or `cropshare run` pull request comment")
    p.add_argument("--workflow", default="")
    p.set_defaults(func=_lazy("commands"))

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
