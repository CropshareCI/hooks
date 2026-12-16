from __future__ import annotations

import sys


def strip(path: str) -> bool:
    with open(path, encoding="utf-8", newline="") as f:
        original = f.read()
    cleaned = "".join(line.rstrip(" \t") + "\n" for line in original.splitlines())
    if cleaned == original:
        return False
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(cleaned)
    print(f"stripped {path}")
    return True


def main(paths: list[str]) -> int:
    changed = [strip(p) for p in paths]
    return 1 if any(changed) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
