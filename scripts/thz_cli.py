#!/usr/bin/env python3
"""Wrapper so the protocol CLI runs straight from the repo checkout."""

from pathlib import Path
import sys

# Appended, not prepended: the integration's select.py would otherwise
# shadow the standard library module that asyncio imports.
sys.path.append(
    str(Path(__file__).resolve().parent.parent / "custom_components" / "lwz_thz")
)

from thzprotocol.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
