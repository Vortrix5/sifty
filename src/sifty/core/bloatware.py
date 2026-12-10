"""Preinstalled Store apps Sifty may remove (engine).

Only apps in ``CATALOG`` can be removed, only for the current user, and never
anything in ``NEVER_REMOVE`` (the Store, winget's App Installer, shared
runtimes and core tools). Removal is recorded so ``sifty debloat undo`` can put
the app back: it reinstalls from the Microsoft Store with winget when the
catalog knows the Store id, and otherwise opens the app's Store page.
"""

from __future__ import annotations

import logging

from ..windows import appx, winget
from . import history
from .models import BloatApp, DebloatReport
from .safety import audit

logger = logging.getLogger("sifty.core")

__all__ = ["CATALOG", "NEVER_REMOVE", "BloatApp", "get", "installed", "remove",
           "restore_app", "is_removable"]

CATALOG: tuple[BloatApp, ...] = (
    BloatApp("Microsoft.BingNews", "Microsoft News", "News feed app.", "9WZDNCRFHVFW"),
    BloatApp("Microsoft.BingWeather", "Weather", "MSN Weather app.", "9WZDNCRFJ3Q2"),
    BloatApp("Microsoft.BingSearch", "Microsoft Bing", "Bing search app.", "9NZBF4GT040C"),
    BloatApp("Microsoft.GetHelp", "Get Help", "Microsoft support chat app.", "9PKDZBMV1H3T"),
    BloatApp("Microsoft.Getstarted", "Tips", "Windows tips app."),
    BloatApp("Microsoft.MicrosoftSolitaireCollection", "Solitaire Collection",
             "Card games with ads."),
    BloatApp("Clipchamp.Clipchamp", "Clipchamp", "Video editor.", "9P1J8S7CCWWT"),
    BloatApp("Microsoft.WindowsFeedbackHub", "Feedback Hub",
             "Send feedback to Microsoft.", "9NBLGGH4R32N"),
    BloatApp("Microsoft.Copilot", "Copilot", "Microsoft Copilot app.", "9NHT9RB2F4HD"),
    BloatApp("Microsoft.MicrosoftOfficeHub", "Microsoft 365 Copilot",
             "Office hub and launcher.", "9WZDNCRD29V9"),
    BloatApp("MSTeams", "Microsoft Teams", "Teams app.", "XP8BT8DW290MPQ"),
    BloatApp("MicrosoftTeams", "Teams (personal, old)", "Older built-in Teams chat."),
    BloatApp("Microsoft.YourPhone", "Phone Link",
             "Connects an Android phone or iPhone.", "9NMPJ99VJBWV"),
    BloatApp("Microsoft.WindowsMaps", "Maps", "Offline maps app."),
    BloatApp("Microsoft.People", "People", "Contacts app (retired)."),
    BloatApp("Microsoft.Todos", "Microsoft To Do", "Task lists.", "9NBLGGH5R558"),
    BloatApp("Microsoft.PowerAutomateDesktop", "Power Automate",
             "Desktop automation.", "9NFTCH6J7FHV"),
    BloatApp("Microsoft.OutlookForWindows", "Outlook (new)", "New Outlook mail app.",
             "9NRX63209R7B"),
    BloatApp("microsoft.windowscommunicationsapps", "Mail and Calendar",
             "Old Mail and Calendar apps (retired)."),
    BloatApp("Microsoft.SkypeApp", "Skype", "Skype (retired)."),
    BloatApp("Microsoft.MixedReality.Portal", "Mixed Reality Portal",
             "VR headset setup."),
    BloatApp("Microsoft.549981C3F5F10", "Cortana", "Cortana (retired)."),
    BloatApp("Microsoft.MicrosoftPCManager", "PC Manager",
             "Microsoft's own cleanup app.", "9PM860492SZD"),
    BloatApp("Microsoft.GamingApp", "Xbox",
             "Xbox app. Needed for Game Pass and some PC games.", "9MV0B5HZVK9Z",
             risk="medium"),
)

# Never removable, even if one ever slipped into the catalog by mistake.
NEVER_REMOVE = frozenset({
    "Microsoft.WindowsStore", "Microsoft.StorePurchaseApp", "Microsoft.DesktopAppInstaller",
    "Microsoft.Winget.Source", "Microsoft.SecHealthUI", "Microsoft.WindowsTerminal",
    "Microsoft.WindowsNotepad", "Microsoft.WindowsCalculator", "Microsoft.Windows.Photos",
    "Microsoft.Paint", "Microsoft.ScreenSketch", "Microsoft.WindowsCamera",
})
NEVER_REMOVE_PREFIXES = ("Microsoft.VCLibs", "Microsoft.UI.Xaml", "Microsoft.NET.",
                         "Microsoft.WindowsAppRuntime", "MicrosoftCorporationII.WinAppRuntime",
                         "Microsoft.Services.Store", "Microsoft.Windows.")

_BY_NAME = {a.name.lower(): a for a in CATALOG}


def get(name: str) -> BloatApp | None:
    return _BY_NAME.get(name.lower())


def is_removable(name: str) -> bool:
    if name in NEVER_REMOVE or name.startswith(NEVER_REMOVE_PREFIXES):
        return False
    return get(name) is not None


def installed() -> list[tuple[BloatApp, appx.AppxPackage]]:
    """Catalog apps currently installed for this user, in catalog order."""
    by_name: dict[str, appx.AppxPackage] = {}
    for pkg in appx.list_packages():
        by_name.setdefault(pkg.name.lower(), pkg)
    return [(app, by_name[app.name.lower()]) for app in CATALOG
            if app.name.lower() in by_name and is_removable(app.name)]


def remove(names: list[str], *, dry_run: bool = True) -> DebloatReport:
    """Remove catalog apps for the current user. Unknown names raise ValueError."""
    unknown = [n for n in names if not is_removable(n)]
    if unknown:
        raise ValueError(f"Not removable by Sifty: {', '.join(unknown)}. "
                         "See `sifty debloat apps list`.")
    report = DebloatReport()
    present = {app.name.lower(): (app, pkg) for app, pkg in installed()}
    todo: list[tuple[BloatApp, appx.AppxPackage]] = []
    for name in dict.fromkeys(names):
        entry = present.get(name.lower())
        if entry is None:
            report.skipped.append((get(name).name, "not installed"))
        else:
            todo.append(entry)
    if dry_run or not todo:
        report.done = [app.name for app, _ in todo]
        return report

    run_id = history.start_run("debloat-apps", ",".join(app.name for app, _ in todo))
    report.run_id = run_id
    for app, pkg in todo:
        snap = history.add_snapshot(
            run_id, app.name, "appx",
            {"name": app.name, "family": pkg.family_name, "store_id": app.store_id},
            pkg.version,
        )
        ok, message = appx.remove(pkg.full_name)
        if ok:
            audit(f"APPX remove {pkg.full_name}")
            report.done.append(app.name)
        else:
            history.mark_snapshots_restored([snap])  # nothing to undo
            report.failed.append((app.name, message))
    history.finish_run(run_id, len(report.done), success=not report.failed)
    return report


def restore_app(target: dict) -> tuple[bool, str]:
    """Bring a removed app back: winget reinstall, else open its Store page."""
    store_id = target.get("store_id")
    if store_id:
        code, output = winget.install_store(store_id)
        if code == 0:
            return True, ""
        logger.warning("winget reinstall of %s failed: %s", store_id, output[-500:])
        return False, f"winget could not reinstall {target['name']} (exit code {code})"
    if target.get("family") and appx.open_store_page(target["family"]):
        return True, f"opened the Store page for {target['name']}; install it there"
    return False, f"reinstall {target['name']} from the Microsoft Store"
