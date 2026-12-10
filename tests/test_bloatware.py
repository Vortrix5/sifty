"""Tests for Store app removal: catalog guards, removal ledger, reinstall on undo."""

from __future__ import annotations

import pytest

from sifty.core import bloatware, history, tweaks
from sifty.windows import appx, winget
from sifty.windows.appx import AppxPackage


def _pkg(name: str) -> AppxPackage:
    return AppxPackage(name, f"{name}_1.0.0.0_x64__8wekyb3d8bbwe",
                       f"{name}_8wekyb3d8bbwe", "1.0.0.0")


@pytest.fixture
def store(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    state = {"installed": [_pkg("Microsoft.BingWeather"), _pkg("Microsoft.WindowsMaps"),
                           _pkg("Microsoft.WindowsStore")],
             "removed": [], "installs": [], "pages": [], "fail": set()}

    def _remove(full_name):
        name = full_name.split("_")[0]
        if name in state["fail"]:
            return False, "Deployment failed"
        state["removed"].append(name)
        state["installed"] = [p for p in state["installed"] if p.name != name]
        return True, ""

    monkeypatch.setattr(appx, "list_packages", lambda: list(state["installed"]))
    monkeypatch.setattr(appx, "remove", _remove)
    monkeypatch.setattr(appx, "open_store_page", lambda fam: state["pages"].append(fam) or True)
    monkeypatch.setattr(winget, "install_store",
                        lambda sid: state["installs"].append(sid) or (0, ""))
    monkeypatch.setattr(tweaks, "is_admin", lambda: False)
    return state


def test_catalog_names_unique_and_never_protected():
    names = [a.name.lower() for a in bloatware.CATALOG]
    assert len(names) == len(set(names))
    for app in bloatware.CATALOG:
        assert app.name not in bloatware.NEVER_REMOVE
        assert not app.name.startswith(bloatware.NEVER_REMOVE_PREFIXES), app.name
        assert app.risk in {"low", "medium"}
        assert "—" not in app.label + app.description


def test_core_apps_are_never_removable():
    for name in ("Microsoft.WindowsStore", "Microsoft.DesktopAppInstaller",
                 "Microsoft.VCLibs.140.00", "Microsoft.UI.Xaml.2.8", "Some.RandomApp"):
        assert not bloatware.is_removable(name)
    with pytest.raises(ValueError):
        bloatware.remove(["Microsoft.WindowsStore"])


def test_installed_lists_only_catalog_apps(store):
    assert [a.name for a, _ in bloatware.installed()] == [
        "Microsoft.BingWeather", "Microsoft.WindowsMaps"]


def test_dry_run_removes_nothing(store):
    report = bloatware.remove(["Microsoft.BingWeather", "Microsoft.BingNews"])
    assert report.done == ["Microsoft.BingWeather"]
    assert report.skipped == [("Microsoft.BingNews", "not installed")]
    assert store["removed"] == [] and report.run_id is None


def test_remove_then_undo_reinstalls_or_opens_store(store):
    report = bloatware.remove(["Microsoft.BingWeather", "Microsoft.WindowsMaps"], dry_run=False)
    assert report.done == ["Microsoft.BingWeather", "Microsoft.WindowsMaps"]
    assert store["removed"] == ["Microsoft.BingWeather", "Microsoft.WindowsMaps"]
    assert history.recent_runs(1)[0].action == "debloat-apps"

    undone = tweaks.undo()
    assert sorted(undone.done) == ["Microsoft.BingWeather", "Microsoft.WindowsMaps"]
    assert store["installs"] == ["9WZDNCRFJ3Q2"]                  # winget for known ids
    assert store["pages"] == ["Microsoft.WindowsMaps_8wekyb3d8bbwe"]  # Store page otherwise
    assert any("Store page" in n for n in undone.notes)
    assert history.last_snapshot_run() is None


def test_failed_removal_leaves_nothing_to_undo(store):
    store["fail"].add("Microsoft.BingWeather")
    report = bloatware.remove(["Microsoft.BingWeather"], dry_run=False)
    assert report.failed == [("Microsoft.BingWeather", "Deployment failed")]
    assert history.last_snapshot_run() is None


def test_parse_packages_handles_single_object_and_version_dicts():
    single = ('{"Name":"Microsoft.BingNews","PackageFullName":"a","PackageFamilyName":"b",'
              '"Version":{"Major":4,"Minor":1,"Build":2,"Revision":0}}')
    pkgs = appx.parse_packages(single)
    assert pkgs == [AppxPackage("Microsoft.BingNews", "a", "b", "4.1.2.0")]
    many = '[{"Name":"X","PackageFullName":"x","PackageFamilyName":"xf","Version":"1.0"},{}]'
    assert [p.name for p in appx.parse_packages(many)] == ["X"]
    assert appx.parse_packages("") == []
