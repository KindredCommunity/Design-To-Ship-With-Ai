#!/usr/bin/env python3
# Convenience wrapper: the canonical Genesis tool is tools/genesis.py.

from __future__ import annotations

import sys

from tools.genesis import main


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
