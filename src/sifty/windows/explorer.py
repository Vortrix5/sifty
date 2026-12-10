"""Restart File Explorer so taskbar and Explorer setting changes show up."""

from __future__ import annotations

import subprocess


def restart() -> bool:
    """Stop and relaunch explorer.exe for the current user. Returns success."""
    try:
        subprocess.run(["taskkill", "/f", "/im", "explorer.exe"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
        subprocess.Popen(["explorer.exe"])
        return True
    except OSError:
        return False
