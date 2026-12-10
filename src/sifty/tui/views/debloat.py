"""Debloat screens: reversible privacy tweaks and preinstalled app removal.

Both follow the Installed-apps pattern: Space or a click marks rows, buttons act
on the marked rows (or the highlighted one), and the status line says what was
done and what was skipped, and why.
"""

from __future__ import annotations

import logging

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Button, DataTable, Static

from ...core import bloatware, tweaks
from ...core.models import DebloatReport
from ..modals import ConfirmModal
from .base import BaseView

logger = logging.getLogger("sifty.tui")

_MARK = "✓"
_UNMARK = " "
_STATE_STYLE = {"applied": "green", "partial": "yellow", "default": "white", "n/a": "dim"}


def summarize(report: DebloatReport, verb: str) -> str:
    """One status line: what was done, what was skipped (and why), what failed."""
    parts = [f"{verb} {len(report.done)}"]
    if report.skipped:
        reasons: dict[str, int] = {}
        for _, reason in report.skipped:
            reasons[reason] = reasons.get(reason, 0) + 1
        detail = ", ".join(f"{n} {r}" for r, n in reasons.items())
        parts.append(f"skipped {len(report.skipped)} ({detail})")
    if report.failed:
        parts.append(f"failed {len(report.failed)}: " + "; ".join(f"{i}: {e}" for i, e in report.failed))
    line = " · ".join(parts)
    if any(r == "needs administrator rights" for _, r in report.skipped):
        line += " · press F2 to relaunch as administrator"
    if report.restart:
        line += " · to see it, " + " and ".join(tweaks.RESTART_HINTS[r] for r in sorted(report.restart))
    return line


class _MarkableView(BaseView):
    """Shared marking behaviour for a DataTable whose first column is the mark."""

    BINDINGS = [("space", "toggle_mark", "Mark")]
    TABLE_ID = ""

    def _init_marks(self) -> None:
        self._marked: set[str] = set()
        self._keys: list[str] = []
        self._pending_status = ""   # outcome to show once the reload finishes

    def _show_after_reload(self, default: str) -> None:
        self._status(self._pending_status or default)
        self._pending_status = ""

    def _table(self) -> DataTable:
        return self.query_one(f"#{self.TABLE_ID}", DataTable)

    def _highlighted_key(self) -> str | None:
        table = self._table()
        idx = table.cursor_row
        if table.row_count and idx is not None and 0 <= idx < len(self._keys):
            return self._keys[idx]
        return None

    def _targets(self) -> list[str]:
        if self._marked:
            return [k for k in self._keys if k in self._marked]
        key = self._highlighted_key()
        return [key] if key else []

    def _set_mark(self, key: str, on: bool) -> None:
        (self._marked.add if on else self._marked.discard)(key)
        if key in self._keys:
            self._table().update_cell(key, self._mark_col, _MARK if on else _UNMARK)

    def _toggle_mark(self, key: str) -> None:
        self._set_mark(key, key not in self._marked)
        self._status(f"{len(self._marked)} marked")

    def action_toggle_mark(self) -> None:
        key = self._highlighted_key()
        if key:
            self._toggle_mark(key)

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.row_key is not None and event.row_key.value is not None:
            self._toggle_mark(event.row_key.value)

    def _status(self, msg: str) -> None:
        self.query_one(".status", Static).update(msg)


class DebloatView(_MarkableView):
    """Privacy, ads and AI tweaks, each reversible."""

    TABLE_ID = "debloat-table"

    def compose(self) -> ComposeResult:
        yield Static("Debloat and privacy", classes="title")
        yield Static(
            "Turn off ads, tracking and AI extras. Space or click marks a tweak; "
            "Apply changes the marked ones. Sifty saves every old value, so Undo "
            "puts things back exactly. Tweaks marked admin need F2.",
            classes="subtle",
        )
        yield DataTable(id=self.TABLE_ID)
        with Horizontal(classes="actions"):
            yield Button("Refresh", id="refresh")
            yield Button("Mark recommended", id="mark-recommended")
            yield Button("Clear marks", id="clear-marks")
            yield Button("Apply", id="apply", variant="warning")
            yield Button("Undo last", id="undo")
        yield Static("", id="debloat-status", classes="status")

    def on_mount(self) -> None:
        self._init_marks()
        table = self._table()
        table.cursor_type = "row"
        self._mark_col, *_ = table.add_columns(" ", "Tweak", "Category", "State", "Notes")
        if self.workers_enabled():
            self.load()

    @work(thread=True, exclusive=True, group="load")
    def load(self) -> None:
        try:
            rows = tweaks.list_status()
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Tweak status failed")
            self.app.call_from_thread(self._status, f"Failed: {exc}")
            return
        self.app.call_from_thread(self._populate, rows)

    def _populate(self, rows) -> None:
        table = self._table()
        table.clear()
        self._keys = []
        for s in rows:
            t = s.tweak
            notes = [n for n in ("admin" if t.requires_admin else "",
                                 f"{t.risk} risk" if t.risk != "low" else "", s.note) if n]
            style = _STATE_STYLE[s.state]
            table.add_row(_MARK if t.id in self._marked else _UNMARK, t.label, t.category,
                          f"[{style}]{s.state}[/{style}]", ", ".join(notes), key=t.id)
            self._keys.append(t.id)
        applied = sum(1 for s in rows if s.state == "applied")
        self._show_after_reload(f"{len(rows)} tweaks · {applied} applied")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button = event.button.id
        if button == "refresh":
            self.load()
        elif button == "mark-recommended":
            for tid in tweaks.PRESETS["recommended"]:
                self._set_mark(tid, True)
            self._status(f"{len(self._marked)} marked (recommended preset)")
        elif button == "clear-marks":
            for tid in list(self._marked):
                self._set_mark(tid, False)
            self._status("Marks cleared")
        elif button == "apply":
            self._apply_flow()
        elif button == "undo":
            self._undo_flow()

    @work
    async def _apply_flow(self) -> None:
        ids = self._targets()
        if not ids:
            self._status("Mark some tweaks first (Space or click).")
            return
        chosen = tweaks.resolve(ids)
        preview = tweaks.apply(chosen, dry_run=True)
        if not preview.done:
            self._status(summarize(preview, "Nothing to apply ·"))
            return
        labels = "\n".join(f"  {tweaks.get(t).label}" for t in preview.done)
        ok = await self.app.push_screen_wait(ConfirmModal(
            f"Apply {len(preview.done)} tweak(s)?\n{labels}\n\nYou can undo them later.",
            confirm_label="Apply",
        ))
        if ok:
            self._status("Applying…")
            self.run_apply(ids)

    @work(thread=True, exclusive=True, group="change")
    def run_apply(self, ids: list[str]) -> None:
        try:
            report = tweaks.apply(tweaks.resolve(ids), dry_run=False)
        except Exception as exc:
            logger.exception("Applying tweaks failed")
            self.app.call_from_thread(self._status, f"Failed: {exc}")
            return
        self.app.call_from_thread(self._after, report, "Applied")

    @work
    async def _undo_flow(self) -> None:
        preview = tweaks.undo(dry_run=True)
        if not preview.done:
            self._status("Nothing to undo.")
            return
        ok = await self.app.push_screen_wait(ConfirmModal(
            "Undo the last debloat run?\n" + "\n".join(f"  {t}" for t in preview.done),
            confirm_label="Undo",
        ))
        if ok:
            self._status("Restoring…")
            self.run_undo()

    @work(thread=True, exclusive=True, group="change")
    def run_undo(self) -> None:
        try:
            report = tweaks.undo()
        except Exception as exc:
            logger.exception("Undoing tweaks failed")
            self.app.call_from_thread(self._status, f"Failed: {exc}")
            return
        self.app.call_from_thread(self._after, report, "Restored")

    def _after(self, report: DebloatReport, verb: str) -> None:
        for tid in report.done:
            self._marked.discard(tid)
        self._pending_status = summarize(report, verb)
        self._status(self._pending_status)
        self.load()
        if report.done:
            self.app.notify(f"{verb} {len(report.done)} tweak(s).", title="Debloat")


class BloatwareView(_MarkableView):
    """Preinstalled Store apps Sifty knows are safe to remove."""

    TABLE_ID = "bloatware-table"

    def compose(self) -> ComposeResult:
        yield Static("Preinstalled apps", classes="title")
        yield Static(
            "Apps Windows ships that most people never use. Removal is for your "
            "account only, and Undo reinstalls them from the Microsoft Store. The "
            "Store, App Installer and core tools are never listed.",
            classes="subtle",
        )
        yield DataTable(id=self.TABLE_ID)
        with Horizontal(classes="actions"):
            yield Button("Refresh", id="refresh")
            yield Button("Clear marks", id="clear-marks")
            yield Button("Remove", id="remove", variant="error")
            yield Button("Undo last", id="undo")
        yield Static("", id="bloatware-status", classes="status")

    def on_mount(self) -> None:
        self._init_marks()
        table = self._table()
        table.cursor_type = "row"
        self._mark_col, *_ = table.add_columns(" ", "App", "What it is", "Undo")
        if self.workers_enabled():
            self.load()

    @work(thread=True, exclusive=True, group="load")
    def load(self) -> None:
        try:
            found = bloatware.installed()
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("Listing Store apps failed")
            self.app.call_from_thread(self._status, f"Failed: {exc}")
            return
        self.app.call_from_thread(self._populate, found)

    def _populate(self, found) -> None:
        table = self._table()
        table.clear()
        self._keys = []
        for app, _pkg in found:
            label = app.label + (" [yellow](medium risk)[/yellow]" if app.risk != "low" else "")
            table.add_row(_MARK if app.name in self._marked else _UNMARK, label,
                          app.description, "reinstalls" if app.store_id else "opens Store page",
                          key=app.name)
            self._keys.append(app.name)
        self._show_after_reload(f"{len(found)} removable apps installed" if found
                                else "None of the apps Sifty knows about are installed.")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button = event.button.id
        if button == "refresh":
            self.load()
        elif button == "clear-marks":
            for name in list(self._marked):
                self._set_mark(name, False)
            self._status("Marks cleared")
        elif button == "remove":
            self._remove_flow()
        elif button == "undo":
            self._undo_flow()

    @work
    async def _remove_flow(self) -> None:
        names = self._targets()
        if not names:
            self._status("Mark some apps first (Space or click).")
            return
        labels = "\n".join(f"  {bloatware.get(n).label}" for n in names)
        ok = await self.app.push_screen_wait(ConfirmModal(
            f"Remove {len(names)} app(s) for your account?\n{labels}\n\n"
            "Undo reinstalls them from the Microsoft Store.",
            confirm_label="Remove",
        ))
        if ok:
            self._status("Removing…")
            self.run_remove(names)

    @work(thread=True, exclusive=True, group="change")
    def run_remove(self, names: list[str]) -> None:
        try:
            report = bloatware.remove(names, dry_run=False)
        except Exception as exc:
            logger.exception("Removing Store apps failed")
            self.app.call_from_thread(self._status, f"Failed: {exc}")
            return
        self.app.call_from_thread(self._after, report, "Removed")

    @work
    async def _undo_flow(self) -> None:
        preview = tweaks.undo(dry_run=True)
        if not preview.done:
            self._status("Nothing to undo.")
            return
        ok = await self.app.push_screen_wait(ConfirmModal(
            "Undo the last debloat run?\n" + "\n".join(f"  {t}" for t in preview.done),
            confirm_label="Undo",
        ))
        if ok:
            self._status("Reinstalling… this can take a minute.")
            self.run_undo()

    @work(thread=True, exclusive=True, group="change")
    def run_undo(self) -> None:
        try:
            report = tweaks.undo()
        except Exception as exc:
            logger.exception("Undoing app removal failed")
            self.app.call_from_thread(self._status, f"Failed: {exc}")
            return
        self.app.call_from_thread(self._after, report, "Restored")

    def _after(self, report: DebloatReport, verb: str) -> None:
        for name in report.done:
            self._marked.discard(name)
        line = summarize(report, verb)
        if report.notes:
            line += " · " + "; ".join(report.notes)
        self._pending_status = line
        self._status(line)
        self.load()
        if report.done:
            self.app.notify(f"{verb} {len(report.done)} app(s).", title="Debloat")
