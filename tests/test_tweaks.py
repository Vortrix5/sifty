"""Tests for debloat tweaks: catalog rules, apply with snapshots, exact undo.

The registry, services and admin check are replaced with in-memory fakes (see
the ``tweak_env`` fixture in conftest.py), so nothing touches the real machine.
"""

from __future__ import annotations

import pytest

from sifty.core import history, services, tweaks
from sifty.windows import registry, sysinfo


@pytest.fixture
def fake(tweak_env):
    return tweak_env


# --- catalog rules ---------------------------------------------------------

def test_catalog_ids_unique_and_categories_known():
    ids = [t.id for t in tweaks.TWEAKS]
    assert len(ids) == len(set(ids))
    assert all(t.category in tweaks.CATEGORIES for t in tweaks.TWEAKS)
    assert all(t.risk in {"low", "medium"} for t in tweaks.TWEAKS)
    assert all(t.restart in {"", "explorer", "signout"} for t in tweaks.TWEAKS)


def test_catalog_only_writes_under_allowed_roots():
    for t in tweaks.TWEAKS:
        assert t.values or t.services, t.id
        for v in t.values:
            assert tweaks.is_allowed_key(v.hive, v.key), (t.id, v.key)


def test_catalog_services_are_on_the_services_allowlist():
    for t in tweaks.TWEAKS:
        for name in t.services:
            assert services.can_manage(name), name


def test_presets_reference_real_tweaks():
    for name, ids in tweaks.PRESETS.items():
        assert ids, name
        assert all(tweaks.get(i) for i in ids), name


def test_catalog_text_has_no_em_dashes():
    for t in tweaks.TWEAKS:
        assert "—" not in t.label + t.description, t.id


def test_resolve_rejects_unknown_ids_and_presets():
    with pytest.raises(ValueError):
        tweaks.resolve(["no-such-tweak"])
    with pytest.raises(ValueError):
        tweaks.resolve(preset="everything")
    assert [t.id for t in tweaks.resolve(preset="no-ads")] == list(tweaks.PRESETS["no-ads"])


def test_disallowed_keys_are_refused():
    assert not tweaks.is_allowed_key("HKLM", r"SYSTEM\CurrentControlSet\Services")
    assert not tweaks.is_allowed_key("HKCU", r"Software\Classes\exefile")
    assert tweaks.is_allowed_key("HKCU", r"Software\Microsoft\Windows")


# --- state -----------------------------------------------------------------

def test_status_reads_applied_default_and_na(fake, monkeypatch):
    fake.add("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
             "HideFileExt", data=0)
    assert tweaks.status(tweaks.get("file-extensions")).state == "applied"
    assert tweaks.status(tweaks.get("hidden-files")).state == "default"
    monkeypatch.setattr(sysinfo, "build_number", lambda: 19045)
    assert tweaks.status(tweaks.get("recall")).state == "n/a"


def test_status_partial_when_only_some_values_match(fake):
    key = r"Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager"
    fake.add("HKCU", key, "SystemPaneSuggestionsEnabled", data=0)
    fake.add("HKCU", key, "SubscribedContent-338388Enabled", data=1)
    assert tweaks.status(tweaks.get("start-suggestions")).state == "partial"


# --- apply / undo ----------------------------------------------------------

def test_dry_run_changes_nothing(fake):
    before = fake.snapshot()
    report = tweaks.apply(tweaks.resolve(preset="recommended"), dry_run=True)
    assert report.done and report.run_id is None
    assert fake.snapshot() == before
    assert history.last_snapshot_run() is None


def test_apply_then_undo_restores_exact_state(fake):
    before = fake.snapshot()
    report = tweaks.apply(tweaks.resolve(["hidden-files", "bing-search", "classic-context-menu"]),
                          dry_run=False)
    assert report.done == ["bing-search", "hidden-files", "classic-context-menu"]
    assert report.restart == {"explorer", "signout"}
    assert fake.read_value("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
                           "Hidden") == (registry.REG_DWORD, 1)
    assert fake.key_exists("HKCU", r"Software\Policies\Microsoft\Windows\Explorer")

    undone = tweaks.undo()
    assert sorted(undone.done) == ["bing-search", "classic-context-menu", "hidden-files"]
    assert fake.snapshot() == before          # values back, created keys gone
    assert history.last_snapshot_run() is None


def test_undo_restores_original_value_type(fake):
    key = r"Software\Microsoft\Windows\CurrentVersion\AdvertisingInfo"
    fake.add("HKCU", key, "Enabled", registry.REG_SZ, "1")
    tweaks.apply([tweaks.get("advertising-id")], dry_run=False)
    assert fake.read_value("HKCU", key, "Enabled") == (registry.REG_DWORD, 0)
    tweaks.undo()
    assert fake.read_value("HKCU", key, "Enabled") == (registry.REG_SZ, "1")


def test_undo_keeps_created_key_that_gained_other_values(fake):
    key = r"Software\Policies\Microsoft\Windows\Explorer"
    tweaks.apply([tweaks.get("bing-search")], dry_run=False)
    fake.add("HKCU", key, "SomethingElse", data=5)   # another program wrote here
    tweaks.undo()
    assert fake.read_value("HKCU", key, "DisableSearchBoxSuggestions") is None
    assert fake.read_value("HKCU", key, "SomethingElse") == (registry.REG_DWORD, 5)


def test_failed_tweak_rolls_back_only_itself(fake):
    fake.fail_on.add("TurnOffWindowsCopilot")
    adv = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"
    report = tweaks.apply(tweaks.resolve(["copilot-button", "hidden-files"]), dry_run=False)
    assert report.done == ["hidden-files"]
    assert report.failed[0][0] == "copilot-button"
    assert fake.read_value("HKCU", adv, "ShowCopilotButton") is None   # first write rolled back
    assert fake.read_value("HKCU", adv, "Hidden") == (registry.REG_DWORD, 1)
    run = history.recent_runs(1)[0]
    assert run.action == "debloat-apply" and run.items == 1 and run.success is False


def test_skips_admin_tweaks_without_admin_and_already_applied(fake, monkeypatch):
    monkeypatch.setattr(tweaks, "is_admin", lambda: False)
    fake.add("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced",
             "HideFileExt", data=0)
    report = tweaks.apply(tweaks.resolve(["widgets", "file-extensions"]), dry_run=False)
    assert report.done == []
    assert dict(report.skipped) == {"file-extensions": "already applied",
                                    "widgets": "needs administrator rights"}


def test_service_tweak_disables_and_restores_start_types(fake):
    tweaks.apply([tweaks.get("telemetry-services")], dry_run=False)
    assert fake.svc == {"DiagTrack": "disabled", "dmwappushservice": "disabled"}
    tweaks.undo(ids=["telemetry-services"])
    assert fake.svc == {"DiagTrack": "auto", "dmwappushservice": "manual"}


def test_undo_by_id_across_runs_returns_to_original(fake):
    adv = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"
    tweaks.apply([tweaks.get("hidden-files")], dry_run=False)
    fake.set_value("HKCU", adv, "Hidden", registry.REG_DWORD, 2)   # user flipped it back
    tweaks.apply([tweaks.get("hidden-files")], dry_run=False)
    tweaks.undo(ids=["hidden-files"])
    assert fake.read_value("HKCU", adv, "Hidden") == (registry.REG_DWORD, 2)
    assert history.snapshots_for_ids(["hidden-files"]) == []


def test_undo_hklm_without_admin_is_skipped_and_kept(fake, monkeypatch):
    tweaks.apply([tweaks.get("widgets")], dry_run=False)
    monkeypatch.setattr(tweaks, "is_admin", lambda: False)
    report = tweaks.undo()
    assert report.skipped == [("widgets", "needs administrator rights")]
    assert history.last_snapshot_run() is not None     # still undoable later


def test_undo_with_nothing_recorded_is_a_noop(fake):
    report = tweaks.undo()
    assert report.done == [] and report.run_id is None
