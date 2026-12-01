"""The frozen build's entry point.

Nothing but the call, so that whatever a future `cli.main` does, the
worker-detection in `multiprocessing.freeze_support` -- which `main` runs
as its first statement -- still happens before it.
"""
import sys

from modfilegen.cli import main

if __name__ == "__main__":
    sys.exit(main())
