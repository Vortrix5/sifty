"""Create a System Restore point (needs Administrator rights)."""

from __future__ import annotations

import subprocess


def create(description: str) -> tuple[bool, str]:
    """Create a restore point. Returns (ok, message).

    Windows allows one restore point per 24 hours by default; a call inside that
    window succeeds without creating a new one, which PowerShell reports as a
    warning.
    """
    quoted = description.replace("'", "''")
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             f"Checkpoint-Computer -Description '{quoted}' "
             "-RestorePointType MODIFY_SETTINGS -ErrorAction Stop"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except OSError as exc:
        return False, str(exc)
    output = (result.stderr or result.stdout).strip()
    if result.returncode != 0:
        return False, output.splitlines()[0] if output else "Checkpoint-Computer failed"
    return True, output.splitlines()[0] if output else ""
