"""Shared fixtures."""

from __future__ import annotations

import pytest

from sifty.core import tweaks
from sifty.windows import registry, services_api, sysinfo


class FakeRegistry:
    """A tiny in-memory registry: keys are (hive, lowercased path)."""

    def __init__(self) -> None:
        self.keys: set[tuple[str, str]] = set()
        self.values: dict[tuple[str, str], dict[str, tuple[int, object]]] = {}
        self.fail_on: set[str] = set()   # value names whose write raises

    @staticmethod
    def _k(hive: str, key: str) -> tuple[str, str]:
        return hive, key.lower()

    def add(self, hive: str, key: str, name: str | None = None,
            reg_type: int = registry.REG_DWORD, data: object = 0) -> None:
        parts = key.split("\\")
        for i in range(1, len(parts) + 1):
            self.keys.add(self._k(hive, "\\".join(parts[:i])))
        if name is not None:
            self.values.setdefault(self._k(hive, key), {})[name] = (reg_type, data)

    def key_exists(self, hive, key):
        return self._k(hive, key) in self.keys

    def read_value(self, hive, key, name):
        return self.values.get(self._k(hive, key), {}).get(name)

    def set_value(self, hive, key, name, reg_type, data):
        if name in self.fail_on:
            raise PermissionError("access denied")
        self.add(hive, key, name, reg_type, data)

    def delete_value(self, hive, key, name):
        self.values.get(self._k(hive, key), {}).pop(name, None)

    def delete_key_if_empty(self, hive, key):
        k = self._k(hive, key)
        if self.values.get(k):
            return False
        prefix = k[1] + "\\"
        if any(h == hive and p.startswith(prefix) for h, p in self.keys):
            return False
        self.keys.discard(k)
        self.values.pop(k, None)
        return True

    def snapshot(self):
        return set(self.keys), {k: dict(v) for k, v in self.values.items()}


@pytest.fixture
def tweak_env(monkeypatch, tmp_path):
    """Fake registry, services and admin check, with history.db in tmp APPDATA."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    reg = FakeRegistry()
    for name in ("key_exists", "read_value", "set_value", "delete_value", "delete_key_if_empty"):
        monkeypatch.setattr(registry, name, getattr(reg, name))
    monkeypatch.setattr(sysinfo, "build_number", lambda: 26100)
    monkeypatch.setattr(tweaks, "is_admin", lambda: True)
    reg.svc = {"DiagTrack": "auto", "dmwappushservice": "manual"}
    monkeypatch.setattr(services_api, "get_start_type", lambda n: reg.svc.get(n))

    def _set(name, mode):
        reg.svc[name] = mode
        return True

    monkeypatch.setattr(services_api, "set_start_type", _set)
    # The usual parents exist on a real machine.
    reg.add("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
            "Hidden", data=2)
    reg.add("HKCU", r"Software\Policies\Microsoft")
    reg.add("HKCU", r"Software\Classes\CLSID")
    reg.add("HKLM", r"SOFTWARE\Policies\Microsoft\Windows")
    return reg
