"""Registry primitives: startup Run keys plus generic value read/write for tweaks."""

from __future__ import annotations

try:  # Windows-only; tests mock these functions.
    import winreg
except ImportError:  # pragma: no cover - non-Windows
    winreg = None  # type: ignore[assignment]

# Value types, mirrored from winreg so callers don't need to import it.
REG_SZ = 1
REG_EXPAND_SZ = 2
REG_BINARY = 3
REG_DWORD = 4
REG_MULTI_SZ = 7
REG_QWORD = 11

RUN_SUBKEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
# Sifty's own backup location for disabled Run entries (reversible disable).
BACKUP_SUBKEY = r"SOFTWARE\Sifty\DisabledStartup"


def _hive(name: str):
    return winreg.HKEY_LOCAL_MACHINE if name == "HKLM" else winreg.HKEY_CURRENT_USER


def list_subkeys(hive_name: str, subkey: str) -> list[str]:
    """Return names of all direct subkeys under ``hive/subkey`` (empty if absent)."""
    if winreg is None:  # pragma: no cover - non-Windows
        return []
    try:
        key = winreg.OpenKey(_hive(hive_name), subkey)
    except OSError:
        return []
    out: list[str] = []
    with key:
        count = winreg.QueryInfoKey(key)[0]  # index 0 = subkey count
        for i in range(count):
            try:
                out.append(winreg.EnumKey(key, i))
            except OSError:
                continue
    return out


def read_key_values(hive_name: str, subkey: str) -> dict[str, str]:
    """Return all string values in ``hive/subkey`` as {name: value} (empty if absent)."""
    if winreg is None:  # pragma: no cover - non-Windows
        return {}
    try:
        key = winreg.OpenKey(_hive(hive_name), subkey)
    except OSError:
        return {}
    out: dict[str, str] = {}
    with key:
        count = winreg.QueryInfoKey(key)[1]  # index 1 = value count
        for i in range(count):
            try:
                name, value, _ = winreg.EnumValue(key, i)
                out[name] = str(value)
            except OSError:
                continue
    return out


def list_run_values(hive_name: str, subkey: str = RUN_SUBKEY) -> list[tuple[str, str]]:
    """Return (name, command) pairs from a Run key (empty if absent)."""
    if winreg is None:  # pragma: no cover - non-Windows
        return []
    try:
        key = winreg.OpenKey(_hive(hive_name), subkey)
    except OSError:
        return []
    out: list[tuple[str, str]] = []
    with key:
        count = winreg.QueryInfoKey(key)[1]
        for i in range(count):
            try:
                name, value, _ = winreg.EnumValue(key, i)
                out.append((name, str(value)))
            except OSError:
                continue
    return out


def write_run_value(hive_name: str, subkey: str, name: str, value: str) -> None:
    """Set a Run value, creating the key if needed (raises on permission error)."""
    key = winreg.CreateKey(_hive(hive_name), subkey)
    with key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)


def delete_run_value(hive_name: str, subkey: str, name: str) -> None:
    """Delete a Run value (raises on permission error / missing value)."""
    with winreg.OpenKey(_hive(hive_name), subkey, 0, winreg.KEY_SET_VALUE) as key:
        winreg.DeleteValue(key, name)


# ---------------------------------------------------------------------------
# Generic values (used by core.tweaks, which decides what may be written)
# ---------------------------------------------------------------------------

def key_exists(hive_name: str, subkey: str) -> bool:
    """True if ``hive/subkey`` exists."""
    if winreg is None:  # pragma: no cover - non-Windows
        return False
    try:
        winreg.OpenKey(_hive(hive_name), subkey).Close()
        return True
    except OSError:
        return False


def read_value(hive_name: str, subkey: str, name: str) -> tuple[int, object] | None:
    """Return ``(type, data)`` for a value, or None if the key or value is absent.

    ``name`` of ``""`` reads the key's default value.
    """
    if winreg is None:  # pragma: no cover - non-Windows
        return None
    try:
        with winreg.OpenKey(_hive(hive_name), subkey) as key:
            data, reg_type = winreg.QueryValueEx(key, name)
            return reg_type, data
    except OSError:
        return None


def set_value(hive_name: str, subkey: str, name: str, reg_type: int, data: object) -> None:
    """Write a value, creating the key path if needed (raises on permission error)."""
    with winreg.CreateKey(_hive(hive_name), subkey) as key:
        winreg.SetValueEx(key, name, 0, reg_type, data)


def delete_value(hive_name: str, subkey: str, name: str) -> None:
    """Delete a value; a missing key or value is not an error."""
    try:
        with winreg.OpenKey(_hive(hive_name), subkey, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)
    except FileNotFoundError:
        return


def delete_key_if_empty(hive_name: str, subkey: str) -> bool:
    """Delete a key only when it has no values and no subkeys. Returns True if gone."""
    if winreg is None:  # pragma: no cover - non-Windows
        return False
    try:
        with winreg.OpenKey(_hive(hive_name), subkey) as key:
            subkeys, values, _ = winreg.QueryInfoKey(key)
    except FileNotFoundError:
        return True
    if subkeys or values:
        return False
    winreg.DeleteKey(_hive(hive_name), subkey)
    return True
