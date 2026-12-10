"""Allow `python -m arche` execution."""

from __future__ import annotations

from arche.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
