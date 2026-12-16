from __future__ import annotations

import sys


def main(paths: list[str]) -> int:
    offending = [p for p in paths if "TODO" in open(p, encoding="utf-8").read()]
    for path in offending:
        print(f"{path}: contains TODO")
    return 1 if offending else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
