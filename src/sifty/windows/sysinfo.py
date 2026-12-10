"""Small facts about the running Windows install."""

from __future__ import annotations

import sys


def build_number() -> int:
    """The Windows build number (e.g. 26100), or 0 when not on Windows."""
    getter = getattr(sys, "getwindowsversion", None)
    return getter().build if getter else 0
