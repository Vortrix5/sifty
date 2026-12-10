"""Tests for the `sifty debloat` CLI (fake registry, see conftest.tweak_env)."""

from __future__ import annotations

import json

from typer.testing import CliRunner

from sifty.cli.app import app
from sifty.core import history

runner = CliRunner()
ADV = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"


def test_list_json_has_every_tweak_with_state(tweak_env):
    result = runner.invoke(app, ["--json", "debloat", "list"])
    assert result.exit_code == 0
    rows = {r["id"]: r for r in json.loads(result.stdout)}
    assert rows["hidden-files"]["state"] == "default"
    assert rows["widgets"]["requires_admin"] is True
    assert {"label", "category", "risk", "restart", "description"} <= set(rows["recall"])


def test_list_rejects_unknown_category(tweak_env):
    result = runner.invoke(app, ["debloat", "list", "--category", "games"])
    assert result.exit_code == 1


def test_apply_is_a_dry_run_by_default(tweak_env):
    result = runner.invoke(app, ["debloat", "apply", "hidden-files"])
    assert result.exit_code == 0
    assert "Would apply 1" in result.output and "Dry-run" in result.output
    assert tweak_env.read_value("HKCU", ADV, "Hidden") == (4, 2)
    assert history.last_snapshot_run() is None


def test_apply_then_undo_round_trip(tweak_env):
    result = runner.invoke(app, ["debloat", "apply", "hidden-files", "--apply", "--yes"])
    assert result.exit_code == 0, result.stdout
    assert "Applied 1" in result.output and "File Explorer" in result.output
    assert tweak_env.read_value("HKCU", ADV, "Hidden") == (4, 1)

    result = runner.invoke(app, ["debloat", "undo", "--yes"])
    assert result.exit_code == 0, result.stdout
    assert "Restored 1" in result.output
    assert tweak_env.read_value("HKCU", ADV, "Hidden") == (4, 2)


def test_apply_needs_ids_or_preset_and_rejects_unknown(tweak_env):
    assert runner.invoke(app, ["debloat", "apply"]).exit_code == 1
    result = runner.invoke(app, ["debloat", "apply", "make-it-fast"])
    assert result.exit_code == 1 and "Unknown tweak" in result.output


def test_apply_reports_admin_skips_honestly(tweak_env, monkeypatch):
    from sifty.core import tweaks
    monkeypatch.setattr(tweaks, "is_admin", lambda: False)
    result = runner.invoke(app, ["debloat", "apply", "widgets"])
    assert "needs administrator rights" in result.output
    assert "--admin" in result.output


def test_cancelled_confirm_changes_nothing(tweak_env):
    result = runner.invoke(app, ["debloat", "apply", "hidden-files", "--apply"], input="n\n")
    assert "Cancelled" in result.output
    assert tweak_env.read_value("HKCU", ADV, "Hidden") == (4, 2)


def test_undo_with_nothing_recorded(tweak_env):
    result = runner.invoke(app, ["debloat", "undo", "--yes"])
    assert result.exit_code == 0 and "Nothing to undo" in result.output


def test_presets_json(tweak_env):
    result = runner.invoke(app, ["--json", "debloat", "presets"])
    assert set(json.loads(result.stdout)) == {"privacy", "no-ads", "recommended"}


def test_apps_remove_refuses_protected_apps(tweak_env):
    result = runner.invoke(app, ["debloat", "apps", "remove", "Microsoft.WindowsStore"])
    assert result.exit_code == 1 and "Not removable" in result.output
