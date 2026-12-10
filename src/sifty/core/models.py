"""Shared domain dataclasses.

Centralised so the engine, CLI, TUI, and AI agent all speak the same types. Each
core module re-exports the ones it owns for ergonomic imports.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class JunkCategory:
    key: str
    label: str
    description: str
    roots: list[Path] = field(default_factory=list)
    requires_admin: bool = False
    # Optional per-entry filter: only files where filter(path) is True are
    # counted and deleted. Used for categories where the root contains a mix
    # of safe and unsafe files (e.g. event-log-archives inside the Logs dir).
    file_filter: Callable[[Path], bool] | None = None


@dataclass
class CategoryScan:
    category: JunkCategory
    size: int
    file_count: int
    existing_roots: list[Path]


@dataclass
class VolumeUsage:
    device: str
    mountpoint: str
    fstype: str
    total: int
    used: int
    free: int

    @property
    def percent(self) -> float:
        return (self.used / self.total * 100) if self.total else 0.0


@dataclass
class InstalledApp:
    name: str
    version: str
    publisher: str
    size_bytes: int
    uninstall_string: str
    source: str


@dataclass
class StartupEntry:
    name: str
    command: str
    location: str          # human-readable origin (registry hive or "Startup folder")
    enabled: bool = True
    kind: str = "run"      # "hkcu-run" | "hklm-run" | "folder"


@dataclass
class Upgrade:
    name: str
    id: str
    current: str
    available: str


@dataclass
class Move:
    src: Path
    dest: Path


@dataclass
class CleanResult:
    bytes_freed: int
    items: int
    skipped: list[str]
    trashed: list[Path]  # original paths sent to the Recycle Bin (apply only)


@dataclass
class Profile:
    name: str
    categories: list[str]  # junk category keys this profile cleans


@dataclass
class ServiceInfo:
    name: str
    label: str
    description: str
    start_type: str   # "auto" | "manual" | "disabled" | "absent"
    present: bool


@dataclass
class Run:
    id: int
    ts: str           # ISO timestamp (UTC)
    action: str       # e.g. "junk"
    detail: str       # e.g. category keys
    bytes_freed: int
    items: int
    success: bool
    restorable: int   # count of trashed items not yet restored


@dataclass(frozen=True)
class RegValue:
    """One registry value a tweak sets. ``name`` of "" is the key's default value."""

    hive: str          # "HKCU" | "HKLM"
    key: str
    name: str
    data: int | str
    type: int = 4      # REG_DWORD (registry.REG_SZ is 1)


@dataclass(frozen=True)
class Tweak:
    """A reversible Windows setting change from Sifty's fixed catalog."""

    id: str
    label: str
    category: str                      # "privacy" | "ads" | "ai" | "ui"
    description: str
    values: tuple[RegValue, ...] = ()
    services: tuple[str, ...] = ()     # optional services set to disabled
    risk: str = "low"                  # "low" | "medium"
    restart: str = ""                  # "" | "explorer" | "signout"
    min_build: int = 0

    @property
    def requires_admin(self) -> bool:
        return bool(self.services) or any(v.hive == "HKLM" for v in self.values)


@dataclass
class TweakStatus:
    tweak: Tweak
    state: str         # "applied" | "partial" | "default" | "n/a"
    note: str = ""


@dataclass(frozen=True)
class BloatApp:
    """A preinstalled Store app Sifty may remove for the current user."""

    name: str                  # AppX package name, e.g. Microsoft.BingWeather
    label: str
    description: str
    store_id: str | None = None   # Microsoft Store product id for reinstall
    risk: str = "low"


@dataclass
class DebloatReport:
    """What an apply/remove/undo did (or, in a dry run, would do)."""

    done: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)   # (id, reason)
    failed: list[tuple[str, str]] = field(default_factory=list)    # (id, error)
    notes: list[str] = field(default_factory=list)
    restart: set[str] = field(default_factory=set)
    run_id: int | None = None
