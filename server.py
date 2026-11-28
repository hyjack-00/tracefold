#!/usr/bin/env python3
"""Root entrypoint for TraceFold HTTP service."""
import sys
from pathlib import Path

SRC = str(Path(__file__).resolve().parent / "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from tracefold.server import *  # noqa: F401, F403
from tracefold.server import main

if __name__ == "__main__":
    main()
