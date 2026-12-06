"""Frozen-exe launcher for Mittified Monitor.

PyInstaller must NOT point at ``src/mittified_monitor/__main__.py``
directly: a script run as ``__main__`` has no parent package, so the
relative import inside it (``from .ui.shell import run``) always fails
in the frozen exe. This launcher imports the package properly and then
hands off to its main().
"""

import sys

from mittified_monitor.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
