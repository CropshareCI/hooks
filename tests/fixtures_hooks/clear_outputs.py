from __future__ import annotations

import json
import sys


def render(notebook: dict) -> str:
    return json.dumps(notebook, indent=1, sort_keys=True) + "\n"


def clear(path: str) -> bool:
    with open(path, encoding="utf-8") as f:
        notebook = json.load(f)
    for cell in notebook.get("cells", []):
        if cell.get("cell_type") == "code":
            cell["outputs"] = []
            cell["execution_count"] = None
    with open(path, encoding="utf-8") as f:
        original = f.read()
    cleaned = render(notebook)
    if cleaned == original:
        return False
    with open(path, "w", encoding="utf-8") as f:
        f.write(cleaned)
    print(f"cleared {path}")
    return True


def main(paths: list[str]) -> int:
    changed = [clear(p) for p in paths]
    return 1 if any(changed) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
