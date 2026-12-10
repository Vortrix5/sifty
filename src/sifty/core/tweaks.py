"""Debloat & privacy tweaks (engine).

A fixed catalog of Windows setting changes: privacy, ads and suggestions, AI
features, and a few Explorer preferences. Nothing outside the catalog can be
written, and every registry key must sit under one of ``ALLOWED_ROOTS``.

Every change is reversible exactly: before writing, Sifty stores what the value
was (or that it did not exist, and which keys it had to create) in the history
ledger. Undo writes the old value back, deletes values that were absent, and
removes only the keys Sifty created, and only if they are empty.
"""

from __future__ import annotations

import base64
import logging

from ..windows import registry, services_api, sysinfo
from ..windows.admin import is_admin
from . import bloatware, history, services
from .models import DebloatReport, RegValue, Tweak, TweakStatus
from .safety import audit

logger = logging.getLogger("sifty.core")

__all__ = [
    "CATEGORIES", "PRESETS", "TWEAKS", "ALLOWED_ROOTS", "Tweak", "TweakStatus",
    "get", "resolve", "status", "list_status", "apply", "undo",
]

CATEGORIES = ("privacy", "ads", "ai", "ui")

# Registry locations a tweak may touch. Anything else is refused at runtime.
ALLOWED_ROOTS: tuple[tuple[str, str], ...] = (
    ("HKCU", "Software\\Microsoft\\"),
    ("HKCU", "Software\\Policies\\Microsoft\\"),
    ("HKCU", "Software\\Classes\\CLSID\\{86ca1aa0-34aa-4e8b-a509-50c905bae2a2}"),
    ("HKLM", "SOFTWARE\\Policies\\Microsoft\\"),
)

_CDM = r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager"
_ADV = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"
_POLICY_NOTE = " Settings may then say some options are managed by your organization."


def _cu(key: str, name: str, data: int | str, type_: int = registry.REG_DWORD) -> RegValue:
    return RegValue("HKCU", key, name, data, type_)


def _lm(key: str, name: str, data: int | str) -> RegValue:
    return RegValue("HKLM", key, name, data)


TWEAKS: tuple[Tweak, ...] = (
    # --- privacy ----------------------------------------------------------
    Tweak("advertising-id", "Advertising ID", "privacy",
          "Stops apps from using your advertising ID to show personalised ads.",
          (_cu(r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo", "Enabled", 0),)),
    Tweak("tailored-experiences", "Tailored experiences", "privacy",
          "Stops Microsoft using your diagnostic data for tips, ads and recommendations.",
          (_cu(r"Software\Microsoft\Windows\CurrentVersion\Privacy",
               "TailoredExperiencesWithDiagnosticDataEnabled", 0),)),
    Tweak("feedback-prompts", "Feedback prompts", "privacy",
          "Stops Windows asking for feedback.",
          (_cu(r"Software\Microsoft\Siuf\Rules", "NumberOfSIUFInPeriod", 0),)),
    Tweak("typing-data", "Inking and typing data", "privacy",
          "Stops Windows collecting what you type and write to build a personal dictionary.",
          (_cu(r"Software\Microsoft\InputPersonalization", "RestrictImplicitInkCollection", 1),
           _cu(r"Software\Microsoft\InputPersonalization", "RestrictImplicitTextCollection", 1),
           _cu(r"Software\Microsoft\InputPersonalization\TrainedDataStore", "HarvestContacts", 0))),
    Tweak("activity-history", "Activity history", "privacy",
          "Stops Windows recording and uploading the apps, files and sites you use."
          + _POLICY_NOTE,
          (_lm(r"SOFTWARE\Policies\Microsoft\Windows\System", "EnableActivityFeed", 0),
           _lm(r"SOFTWARE\Policies\Microsoft\Windows\System", "PublishUserActivities", 0),
           _lm(r"SOFTWARE\Policies\Microsoft\Windows\System", "UploadUserActivities", 0))),
    Tweak("telemetry-level", "Diagnostic data: required only", "privacy",
          "Limits diagnostic data to the required minimum and locks the setting there."
          + _POLICY_NOTE,
          (_lm(r"SOFTWARE\Policies\Microsoft\Windows\DataCollection", "AllowTelemetry", 1),),
          risk="medium"),
    Tweak("telemetry-services", "Telemetry services", "privacy",
          "Disables the Connected User Experiences and Telemetry service and its WAP push "
          "helper. Windows Update and the Store keep working.",
          services=("DiagTrack", "dmwappushservice"), risk="medium"),
    # --- ads and suggestions ---------------------------------------------
    Tweak("start-suggestions", "Start menu suggestions", "ads",
          "Removes suggested and promoted apps from Start.",
          (_cu(_CDM, "SystemPaneSuggestionsEnabled", 0),
           _cu(_CDM, "SubscribedContent-338388Enabled", 0))),
    Tweak("lockscreen-tips", "Lock screen tips and ads", "ads",
          "Removes fun facts, tips and promotions from the lock screen.",
          (_cu(_CDM, "RotatingLockScreenOverlayEnabled", 0),
           _cu(_CDM, "SubscribedContent-338387Enabled", 0))),
    Tweak("settings-suggestions", "Suggestions in Settings", "ads",
          "Removes suggested content from the Settings app.",
          (_cu(_CDM, "SubscribedContent-338393Enabled", 0),
           _cu(_CDM, "SubscribedContent-353694Enabled", 0),
           _cu(_CDM, "SubscribedContent-353696Enabled", 0))),
    Tweak("windows-tips", "Tips and suggestions", "ads",
          "Stops the tips and suggestion notifications Windows shows while you work.",
          (_cu(_CDM, "SubscribedContent-338389Enabled", 0),
           _cu(_CDM, "SoftLandingEnabled", 0))),
    Tweak("sponsored-apps", "Automatic sponsored apps", "ads",
          "Stops Windows quietly installing suggested apps and games. Apps already "
          "installed stay; remove them with `sifty debloat apps`.",
          (_cu(_CDM, "SilentInstalledAppsEnabled", 0),
           _cu(_CDM, "OemPreInstalledAppsEnabled", 0),
           _cu(_CDM, "PreInstalledAppsEnabled", 0))),
    Tweak("finish-setup-nag", "\"Finish setting up\" screen", "ads",
          "Stops the full-screen prompt to finish setting up your device after updates.",
          (_cu(r"Software\Microsoft\Windows\CurrentVersion\UserProfileEngagement",
               "ScoobeSystemSettingEnabled", 0),)),
    Tweak("explorer-ads", "File Explorer promotions", "ads",
          "Removes OneDrive and Microsoft 365 promotions from File Explorer.",
          (_cu(_ADV, "ShowSyncProviderNotifications", 0),), restart="explorer"),
    Tweak("start-recommendations", "Start menu recommendations", "ads",
          "Removes recommended tips, shortcuts and new apps from Start.",
          (_cu(_ADV, "Start_IrisRecommendations", 0),), restart="explorer", min_build=22000),
    # --- AI and web --------------------------------------------------------
    Tweak("bing-search", "Web results in Start search", "ai",
          "Keeps Start search local: no Bing results or web suggestions.",
          (_cu(r"Software\Microsoft\Windows\CurrentVersion\Search", "BingSearchEnabled", 0),
           _cu(r"Software\Policies\Microsoft\Windows\Explorer", "DisableSearchBoxSuggestions", 1)),
          restart="signout"),
    Tweak("copilot-button", "Copilot button", "ai",
          "Hides the Copilot taskbar button and turns off the built-in Copilot sidebar. "
          "To remove the Copilot app itself, use `sifty debloat apps`.",
          (_cu(_ADV, "ShowCopilotButton", 0),
           _cu(r"Software\Policies\Microsoft\Windows\WindowsCopilot", "TurnOffWindowsCopilot", 1)),
          restart="explorer", min_build=22621),
    Tweak("recall", "Recall snapshots", "ai",
          "Stops Recall saving snapshots of your screen (Copilot+ PCs).",
          (_cu(r"Software\Policies\Microsoft\Windows\WindowsAI", "DisableAIDataAnalysis", 1),),
          restart="signout", min_build=26100),
    # --- Explorer and taskbar ----------------------------------------------
    Tweak("file-extensions", "Show file extensions", "ui",
          "Shows extensions like .exe and .pdf, which makes disguised files easy to spot.",
          (_cu(_ADV, "HideFileExt", 0),), restart="explorer"),
    Tweak("hidden-files", "Show hidden files", "ui",
          "Shows hidden files and folders in File Explorer.",
          (_cu(_ADV, "Hidden", 1),), restart="explorer"),
    Tweak("classic-context-menu", "Classic right-click menu", "ui",
          "Brings back the full right-click menu without \"Show more options\".",
          (_cu(r"Software\Classes\CLSID\{86ca1aa0-34aa-4e8b-a509-50c905bae2a2}\InprocServer32",
               "", "", registry.REG_SZ),),
          restart="explorer", min_build=22000),
    Tweak("widgets", "Widgets", "ui",
          "Turns off the Widgets board and its news feed on the taskbar." + _POLICY_NOTE,
          (_lm(r"SOFTWARE\Policies\Microsoft\Dsh", "AllowNewsAndInterests", 0),),
          restart="explorer", min_build=22000),
)

_BY_ID = {t.id: t for t in TWEAKS}

PRESETS: dict[str, tuple[str, ...]] = {
    "privacy": ("advertising-id", "tailored-experiences", "feedback-prompts",
                "typing-data", "activity-history", "telemetry-level"),
    "no-ads": ("start-suggestions", "lockscreen-tips", "settings-suggestions",
               "windows-tips", "sponsored-apps", "finish-setup-nag", "explorer-ads",
               "start-recommendations"),
    "recommended": ("advertising-id", "tailored-experiences", "feedback-prompts",
                    "typing-data", "activity-history", "start-suggestions",
                    "lockscreen-tips", "settings-suggestions", "windows-tips",
                    "sponsored-apps", "finish-setup-nag", "explorer-ads",
                    "start-recommendations", "bing-search", "copilot-button",
                    "recall", "file-extensions"),
}

RESTART_HINTS = {
    "explorer": "restart File Explorer (or sign out)",
    "signout": "sign out and back in",
}


def get(tweak_id: str) -> Tweak | None:
    return _BY_ID.get(tweak_id)


def resolve(ids: list[str] | None = None, preset: str | None = None) -> list[Tweak]:
    """Turn ids and/or a preset into tweaks, in catalog order. Raises on unknowns."""
    wanted: set[str] = set(ids or [])
    if preset:
        if preset not in PRESETS:
            raise ValueError(f"Unknown preset '{preset}'. Choose from: {', '.join(PRESETS)}.")
        wanted |= set(PRESETS[preset])
    unknown = sorted(wanted - _BY_ID.keys())
    if unknown:
        raise ValueError(f"Unknown tweak id(s): {', '.join(unknown)}. "
                         "See `sifty debloat list`.")
    return [t for t in TWEAKS if t.id in wanted]


def is_allowed_key(hive: str, key: str) -> bool:
    return any(hive == h and key.lower().startswith(root.lower()) for h, root in ALLOWED_ROOTS)


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def _value_matches(v: RegValue) -> bool:
    current = registry.read_value(v.hive, v.key, v.name)
    return current is not None and current[1] == v.data


def status(tweak: Tweak) -> TweakStatus:
    """Whether a tweak is applied on this machine."""
    if tweak.min_build and sysinfo.build_number() < tweak.min_build:
        return TweakStatus(tweak, "n/a", "needs a newer Windows build")
    parts = [_value_matches(v) for v in tweak.values]
    present = [s for s in tweak.services if services.is_present(s)]
    if tweak.services and not present and not tweak.values:
        return TweakStatus(tweak, "n/a", "services not installed")
    parts += [services_api.get_start_type(s) == "disabled" for s in present]
    if all(parts):
        return TweakStatus(tweak, "applied")
    return TweakStatus(tweak, "partial" if any(parts) else "default")


def list_status(category: str | None = None) -> list[TweakStatus]:
    return [status(t) for t in TWEAKS if category in (None, t.category)]


# ---------------------------------------------------------------------------
# Apply
# ---------------------------------------------------------------------------

def _encode(data: object) -> object:
    return {"b64": base64.b64encode(data).decode()} if isinstance(data, bytes) else data


def _decode(data: object) -> object:
    if isinstance(data, dict) and "b64" in data:
        return base64.b64decode(data["b64"])
    return data


def _missing_keys(hive: str, key: str) -> list[str]:
    """Keys along ``key`` that do not exist yet, outermost first."""
    parts = key.split("\\")
    paths = ["\\".join(parts[:i]) for i in range(1, len(parts) + 1)]
    missing: list[str] = []
    for path in paths:
        if missing or not registry.key_exists(hive, path):
            missing.append(path)
    return missing


def _apply_one(run_id: int, tweak: Tweak) -> None:
    """Snapshot then change every part of one tweak. Raises OSError on failure."""
    for v in tweak.values:
        if not is_allowed_key(v.hive, v.key):  # catalog bug guard; never expected
            raise OSError(f"refusing to write outside the allowed registry roots: {v.key}")
        if _value_matches(v):
            continue
        for path in _missing_keys(v.hive, v.key):
            history.add_snapshot(run_id, tweak.id, "key", {"hive": v.hive, "key": path}, None)
        current = registry.read_value(v.hive, v.key, v.name)
        prior = None if current is None else {"type": current[0], "data": _encode(current[1])}
        history.add_snapshot(run_id, tweak.id, "value",
                             {"hive": v.hive, "key": v.key, "name": v.name}, prior)
        registry.set_value(v.hive, v.key, v.name, v.type, v.data)
    for name in tweak.services:
        start_type = services_api.get_start_type(name)
        if start_type is None or start_type == "disabled":
            continue
        history.add_snapshot(run_id, tweak.id, "service", {"service": name}, start_type)
        if not services.set_start_type(name, "disabled"):
            raise OSError(f"could not disable the {name} service")


def apply(tweaks: list[Tweak], *, dry_run: bool = True) -> DebloatReport:
    """Apply tweaks, snapshotting first. In a dry run, report what would change."""
    report = DebloatReport()
    admin = is_admin()
    todo: list[Tweak] = []
    for tweak in tweaks:
        st = status(tweak)
        if st.state == "n/a":
            report.skipped.append((tweak.id, f"doesn't apply here ({st.note})"))
        elif st.state == "applied":
            report.skipped.append((tweak.id, "already applied"))
        elif tweak.requires_admin and not admin:
            report.skipped.append((tweak.id, "needs administrator rights"))
        else:
            todo.append(tweak)
    if dry_run or not todo:
        report.done = [t.id for t in todo]
        return report

    run_id = history.start_run("debloat-apply", ",".join(t.id for t in todo))
    report.run_id = run_id
    for tweak in todo:
        try:
            _apply_one(run_id, tweak)
        except OSError as exc:
            logger.exception("Failed to apply tweak %s", tweak.id)
            # Roll back only what this run changed for this tweak.
            partial = [s for s in history.snapshots_for_run(run_id)
                       if s["tweak_id"] == tweak.id]
            _restore(partial, DebloatReport())
            report.failed.append((tweak.id, str(exc) or exc.__class__.__name__))
            continue
        audit(f"TWEAK apply {tweak.id}")
        report.done.append(tweak.id)
        if tweak.restart:
            report.restart.add(tweak.restart)
    history.finish_run(run_id, len(report.done), success=not report.failed)
    return report


# ---------------------------------------------------------------------------
# Undo
# ---------------------------------------------------------------------------

def _needs_admin(snap: dict) -> bool:
    return snap["kind"] == "service" or snap["target"].get("hive") == "HKLM"


def _restore_one(snap: dict) -> str:
    """Put one snapshot back; returns a note for the user. Raises OSError on failure."""
    kind, target, prior = snap["kind"], snap["target"], snap["prior"]
    if kind == "value":
        if not is_allowed_key(target["hive"], target["key"]):
            raise OSError(f"refusing to write outside the allowed registry roots: {target['key']}")
        if prior is None:
            registry.delete_value(target["hive"], target["key"], target["name"])
        else:
            registry.set_value(target["hive"], target["key"], target["name"],
                               int(prior["type"]), _decode(prior["data"]))
    elif kind == "key":
        if is_allowed_key(target["hive"], target["key"] + "\\"):
            registry.delete_key_if_empty(target["hive"], target["key"])
        # A created ancestor above the allowed roots (e.g. ...\Policies\Microsoft)
        # is left in place: it is harmless and may be shared with other software.
    elif kind == "service":
        if prior in {"auto", "manual", "disabled"} and \
                not services.set_start_type(target["service"], prior):
            raise OSError(f"could not restore the {target['service']} service")
    elif kind == "appx":
        ok, message = bloatware.restore_app(target)
        if not ok:
            raise OSError(message)
        return message
    else:
        raise OSError(f"unknown snapshot kind {kind}")
    return ""


def _restore(snaps: list[dict], report: DebloatReport) -> DebloatReport:
    admin = is_admin()
    blocked = {s["tweak_id"] for s in snaps if _needs_admin(s) and not admin}
    restored_ids: list[int] = []
    failed: dict[str, str] = {}
    for snap in snaps:  # newest first, so keys are removed after their values
        tid = snap["tweak_id"]
        if tid in blocked or tid in failed:
            continue
        try:
            note = _restore_one(snap)
            restored_ids.append(snap["id"])
            if note:
                report.notes.append(note)
        except OSError as exc:
            logger.exception("Failed to restore snapshot %s", snap["id"])
            failed[tid] = str(exc) or exc.__class__.__name__
    history.mark_snapshots_restored(restored_ids)
    ordered = list(dict.fromkeys(s["tweak_id"] for s in snaps))
    for tid in ordered:
        if tid in blocked:
            report.skipped.append((tid, "needs administrator rights"))
        elif tid in failed:
            report.failed.append((tid, failed[tid]))
        else:
            report.done.append(tid)
            audit(f"TWEAK undo {tid}")
            tweak = get(tid)
            if tweak and tweak.restart:
                report.restart.add(tweak.restart)
    return report


def undo(*, ids: list[str] | None = None, run_id: int | None = None,
         dry_run: bool = False) -> DebloatReport:
    """Restore the saved state for some ids, a run, or (default) the last run."""
    report = DebloatReport()
    if ids:
        snaps = history.snapshots_for_ids(ids)
    else:
        run_id = run_id if run_id is not None else history.last_snapshot_run()
        snaps = history.snapshots_for_run(run_id) if run_id is not None else []
    report.run_id = run_id
    if not snaps:
        return report
    if dry_run:
        report.done = list(dict.fromkeys(s["tweak_id"] for s in snaps))
        return report
    return _restore(snaps, report)
