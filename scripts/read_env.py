"""Read a KEY=value line from an env file.

Usage: python scripts/read_env.py <file> <KEY>
Prints the value (quotes stripped). Exits 1 when the key is missing.
"""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) != 3:
        return 2
    path = Path(sys.argv[1])
    key = sys.argv[2]
    if not path.exists():
        return 1
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() != key:
            continue
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        print(v)
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
