#!/usr/bin/env python3
# tools/council_cli.py — thin wrapper around the Wizard.

from __future__ import annotations

import sys

from tools.os_wizard import main


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
