"""CLI entry point for `python -m graphy_worker`."""

import sys

from .server import main

if __name__ == "__main__":
    sys.exit(main())
