"""TUI tests for the Debloat and Preinstalled tabs (fake registry, see conftest)."""

from __future__ import annotations

import pytest
from textual.widgets import Button, DataTable, Static

from sifty.core import bloatware, tweaks
from sifty.core.models import DebloatReport
from sifty.tui.app import SiftyApp
from sifty.tui.modals import ConfirmModal
from sifty.tui.views import BloatwareView, DebloatView
from sifty.tui.views.debloat import summarize
from sifty.windows import appx

ADV = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"


def _status(view) -> str:
    return str(view.query_one(".status", Static).render())


async def _open(pilot, key, view_cls):
    await pilot.app.show(key)
    await pilot.pause()
    await pilot.pause()
    return pilot.app.query_one(view_cls)


async def test_debloat_tab_lists_tweaks_with_state(tweak_env):
    async with SiftyApp(start_workers=False).run_test() as pilot:
        view = await _open(pilot, "debloat", DebloatView)
        view._populate(tweaks.list_status())
        await pilot.pause()
        assert pilot.app.query_one("#debloat-table", DataTable).row_count == len(tweaks.TWEAKS)
        assert f"{len(tweaks.TWEAKS)} tweaks" in _status(view)


async def test_mark_recommended_then_apply_changes_after_confirm(tweak_env):
    async with SiftyApp(start_workers=False).run_test(size=(140, 50)) as pilot:
        view = await _open(pilot, "debloat", DebloatView)
        view._populate(tweaks.list_status())
        await pilot.pause()
        view.on_button_pressed(Button.Pressed(view.query_one("#mark-recommended", Button)))
        assert view._marked == set(tweaks.PRESETS["recommended"])

        view._marked = {"hidden-files"}
        view._apply_flow()
        await pilot.pause()
        assert isinstance(pilot.app.screen, ConfirmModal)
        assert tweak_env.read_value("HKCU", ADV, "Hidden") == (4, 2)   # nothing before confirm
        await pilot.click("#confirm")
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()
        assert tweak_env.read_value("HKCU", ADV, "Hidden") == (4, 1)


async def test_apply_cancel_changes_nothing(tweak_env):
    async with SiftyApp(start_workers=False).run_test() as pilot:
        view = await _open(pilot, "debloat", DebloatView)
        view._populate(tweaks.list_status())
        view._marked = {"hidden-files"}
        view._apply_flow()
        await pilot.pause()
        await pilot.press("escape")
        await pilot.app.workers.wait_for_complete()
        assert tweak_env.read_value("HKCU", ADV, "Hidden") == (4, 2)


async def test_apply_with_nothing_marked_says_so(tweak_env):
    async with SiftyApp(start_workers=False).run_test() as pilot:
        view = await _open(pilot, "debloat", DebloatView)
        view._apply_flow()
        await pilot.pause()
        assert "Mark some tweaks" in _status(view)


def test_summarize_reports_skips_and_admin_hint():
    report = DebloatReport(done=["a"], skipped=[("b", "needs administrator rights"),
                                                ("c", "already applied")],
                           restart={"explorer"})
    line = summarize(report, "Applied")
    assert line.startswith("Applied 1")
    assert "1 needs administrator rights" in line and "1 already applied" in line
    assert "F2" in line and "File Explorer" in line


@pytest.fixture
def fake_store(monkeypatch):
    pkg = appx.AppxPackage("Microsoft.BingWeather", "Microsoft.BingWeather_1_x64__x",
                           "Microsoft.BingWeather_x", "1")
    monkeypatch.setattr(appx, "list_packages", lambda: [pkg])
    return pkg


async def test_preinstalled_tab_lists_catalog_apps(tweak_env, fake_store):
    async with SiftyApp(start_workers=False).run_test() as pilot:
        view = await _open(pilot, "bloatware", BloatwareView)
        view._populate(bloatware.installed())
        await pilot.pause()
        assert pilot.app.query_one("#bloatware-table", DataTable).row_count == 1
        assert "1 removable app" in _status(view)
