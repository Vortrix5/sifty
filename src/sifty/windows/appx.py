"""Store (AppX/MSIX) package primitives, via PowerShell.

Only lists and removes packages for the current user. Which packages may be
removed is decided in ``core.debloat_apps``, never here.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass


@dataclass(frozen=True)
class AppxPackage:
    name: str          # e.g. Microsoft.BingWeather
    full_name: str     # name_version_arch__publisherid
    family_name: str   # name_publisherid
    version: str


_LIST_SCRIPT = (
    "Get-AppxPackage | Select-Object Name,PackageFullName,PackageFamilyName,Version"
    " | ConvertTo-Json -Compress"
)


def _powershell(script: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + script],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def parse_packages(text: str) -> list[AppxPackage]:
    """Parse ``ConvertTo-Json`` output (a single object or a list)."""
    text = text.strip()
    if not text:
        return []
    data = json.loads(text)
    if isinstance(data, dict):
        data = [data]
    out: list[AppxPackage] = []
    for row in data:
        if not isinstance(row, dict) or not row.get("Name"):
            continue
        version = row.get("Version") or ""
        if isinstance(version, dict):  # older PowerShell serialises System.Version
            version = ".".join(str(version.get(k, 0)) for k in
                               ("Major", "Minor", "Build", "Revision"))
        out.append(AppxPackage(
            name=str(row["Name"]),
            full_name=str(row.get("PackageFullName") or ""),
            family_name=str(row.get("PackageFamilyName") or ""),
            version=str(version),
        ))
    return out


def list_packages() -> list[AppxPackage]:
    """Packages installed for the current user (empty on failure)."""
    try:
        result = _powershell(_LIST_SCRIPT)
    except OSError:
        return []
    if result.returncode != 0:
        return []
    try:
        return parse_packages(result.stdout)
    except json.JSONDecodeError:
        return []


def remove(full_name: str) -> tuple[bool, str]:
    """Remove one package for the current user. Returns (ok, error message)."""
    quoted = full_name.replace("'", "''")
    try:
        result = _powershell(f"Remove-AppxPackage -Package '{quoted}' -ErrorAction Stop")
    except OSError as exc:
        return False, str(exc)
    if result.returncode == 0:
        return True, ""
    lines = (result.stderr or result.stdout).strip().splitlines()
    return False, lines[0] if lines else "Remove-AppxPackage failed"


def open_store_page(family_name: str) -> bool:
    """Open the Microsoft Store page for a package family. Returns success."""
    try:
        os.startfile(f"ms-windows-store://pdp/?PFN={family_name}")  # type: ignore[attr-defined]
        return True
    except (OSError, AttributeError):
        return False
