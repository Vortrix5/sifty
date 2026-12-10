"""Tests for the agent's debloat tools (fake registry, see conftest.tweak_env)."""

from __future__ import annotations

from sifty.ai import tools

ADV = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Advanced"


def test_debloat_tools_are_registered_with_the_right_risk():
    assert tools.get("list_tweaks").risk == "read"
    assert tools.get("apply_tweaks").risk == "high"
    assert tools.get("undo_tweaks").risk == "low"


def test_list_tweaks_returns_a_table(tweak_env):
    res = tools.get("list_tweaks").handler({"category": "ui"})
    assert res.has_table
    assert {r[0] for r in res.rows} == {"file-extensions", "hidden-files",
                                        "classic-context-menu", "widgets"}


def test_apply_tweaks_rejects_ids_outside_the_catalog(tweak_env):
    res = tools.get("apply_tweaks").handler({"ids": ["delete-system32"]})
    assert "Unknown tweak" in res.summary
    assert tweak_env.read_value("HKCU", ADV, "Hidden") == (4, 2)


def test_apply_then_undo_tweaks(tweak_env):
    res = tools.get("apply_tweaks").handler({"ids": ["hidden-files"]})
    assert "Applied 1" in res.summary and "undo" in res.summary
    assert tweak_env.read_value("HKCU", ADV, "Hidden") == (4, 1)
    res = tools.get("undo_tweaks").handler({})
    assert "Restored 1" in res.summary
    assert tweak_env.read_value("HKCU", ADV, "Hidden") == (4, 2)


def test_apply_tweaks_needs_something(tweak_env):
    assert "No tweaks" in tools.get("apply_tweaks").handler({}).summary


def test_undo_tweaks_with_nothing_recorded(tweak_env):
    assert "Nothing recorded" in tools.get("undo_tweaks").handler({}).summary
