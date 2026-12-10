"""`sifty debloat` - reversible privacy tweaks and preinstalled app removal."""

from __future__ import annotations

import typer
from rich.table import Table

from ...console import confirm, console, error, success, warn
from ...core import bloatware, tweaks
from ...core.models import DebloatReport
from ...windows import explorer, restore_point
from ...windows.admin import is_admin
from .. import output

app = typer.Typer(
    no_args_is_help=True,
    help="Turn off ads, tracking and AI extras, and remove preinstalled apps. "
         "Every change can be undone.",
)
apps_app = typer.Typer(no_args_is_help=True, help="Remove preinstalled Store apps (current user).")
app.add_typer(apps_app, name="apps")

_STATE_STYLE = {"applied": "green", "partial": "yellow", "default": "white", "n/a": "dim"}


def _report_payload(report: DebloatReport) -> dict:
    return {
        "done": report.done,
        "skipped": [{"id": i, "reason": r} for i, r in report.skipped],
        "failed": [{"id": i, "error": e} for i, e in report.failed],
        "notes": report.notes,
        "restart": sorted(report.restart),
        "run_id": report.run_id,
    }


def _print_skips(report: DebloatReport) -> None:
    for item_id, reason in report.skipped:
        console.print(f"  [dim]skipped[/dim] {item_id}: {reason}")
    if any(r == "needs administrator rights" for _, r in report.skipped):
        console.print("[dim]Re-run with `sifty --admin debloat ...` to include the skipped ones.[/dim]")


def _print_result(report: DebloatReport, verb: str) -> None:
    if report.done:
        success(f"{verb} {len(report.done)}: {', '.join(report.done)}")
    for item_id, err in report.failed:
        error(f"{item_id}: {err}")
    for note in report.notes:
        console.print(f"[dim]{note}[/dim]")
    _print_skips(report)
    if report.restart:
        hints = " and ".join(tweaks.RESTART_HINTS[r] for r in sorted(report.restart))
        console.print(f"[yellow]Some changes show up after you {hints}.[/yellow]")


# ---------------------------------------------------------------------------
# Tweaks
# ---------------------------------------------------------------------------

@app.command("list")
def list_cmd(
    category: str = typer.Option(None, "--category", "-c",
                                 help="privacy, ads, ai or ui."),
) -> None:
    """Show every tweak and whether it is applied on this PC."""
    if category and category not in tweaks.CATEGORIES:
        error(f"--category must be one of: {', '.join(tweaks.CATEGORIES)}.")
        raise typer.Exit(1)
    rows = tweaks.list_status(category)
    if output.json_enabled():
        output.emit([
            {"id": s.tweak.id, "label": s.tweak.label, "category": s.tweak.category,
             "state": s.state, "note": s.note, "risk": s.tweak.risk,
             "requires_admin": s.tweak.requires_admin, "restart": s.tweak.restart,
             "description": s.tweak.description}
            for s in rows
        ])
        return
    table = Table(title="Debloat and privacy tweaks")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Tweak")
    table.add_column("State")
    table.add_column("Notes", style="dim")
    for s in rows:
        notes = []
        if s.tweak.requires_admin:
            notes.append("admin")
        if s.tweak.risk != "low":
            notes.append(f"{s.tweak.risk} risk")
        if s.note:
            notes.append(s.note)
        style = _STATE_STYLE[s.state]
        table.add_row(s.tweak.id, s.tweak.label, f"[{style}]{s.state}[/{style}]", ", ".join(notes))
    console.print(table)
    console.print("[dim]Presets: " + ", ".join(tweaks.PRESETS) +
                  ". Try `sifty debloat apply --preset recommended`.[/dim]")


@app.command("show")
def show_cmd(tweak_id: str = typer.Argument(..., help="Tweak id from `sifty debloat list`.")) -> None:
    """Explain one tweak: what it changes and its tradeoffs."""
    tweak = tweaks.get(tweak_id)
    if tweak is None:
        error(f"Unknown tweak '{tweak_id}'. See `sifty debloat list`.")
        raise typer.Exit(1)
    st = tweaks.status(tweak)
    console.print(f"[bold]{tweak.label}[/bold] [dim]({tweak.id}, {tweak.category})[/dim]")
    console.print(tweak.description)
    console.print(f"State: {st.state}{f' ({st.note})' if st.note else ''}  "
                  f"Risk: {tweak.risk}  Admin: {'yes' if tweak.requires_admin else 'no'}")
    for v in tweak.values:
        name = v.name or "(default)"
        console.print(f"  [dim]{v.hive}\\{v.key}[/dim]  {name} = {v.data!r}")
    for svc in tweak.services:
        console.print(f"  [dim]service[/dim] {svc} -> disabled")


@app.command("presets")
def presets_cmd() -> None:
    """List the built-in presets and the tweaks in each."""
    if output.json_enabled():
        output.emit({name: list(ids) for name, ids in tweaks.PRESETS.items()})
        return
    for name, ids in tweaks.PRESETS.items():
        console.print(f"[bold cyan]{name}[/bold cyan]: {', '.join(ids)}")


@app.command("apply")
def apply_cmd(
    ids: list[str] = typer.Argument(None, help="Tweak ids to apply."),
    preset: str = typer.Option(None, "--preset", "-p", help="privacy, no-ads or recommended."),
    apply: bool = typer.Option(False, "--apply", help="Actually change the settings."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt."),
    make_restore_point: bool = typer.Option(
        False, "--restore-point", help="Create a System Restore point first (needs admin)."),
    restart_explorer: bool = typer.Option(
        False, "--restart-explorer", help="Restart File Explorer afterwards."),
) -> None:
    """Apply tweaks. Dry-run unless --apply is given; undo with `sifty debloat undo`."""
    if not ids and not preset:
        error("Name some tweak ids or a --preset. See `sifty debloat list`.")
        raise typer.Exit(1)
    try:
        chosen = tweaks.resolve(ids, preset)
    except ValueError as exc:
        error(str(exc))
        raise typer.Exit(1) from None

    preview = tweaks.apply(chosen, dry_run=True)
    if not apply:
        if output.json_enabled():
            output.emit(_report_payload(preview))
            return
        if preview.done:
            console.print(f"Would apply {len(preview.done)} tweak(s):")
            for tid in preview.done:
                console.print(f"  [cyan]{tid}[/cyan]  {tweaks.get(tid).label}")
        else:
            console.print("Nothing to apply.")
        _print_skips(preview)
        console.print("[dim]Dry-run - nothing changed. Re-run with --apply to apply.[/dim]")
        return
    if not preview.done:
        console.print("Nothing to apply.")
        _print_skips(preview)
        return
    if not confirm(f"Apply {len(preview.done)} tweak(s)? You can undo them later.", assume_yes=yes):
        warn("Cancelled.")
        return
    if make_restore_point:
        if not is_admin():
            warn("Skipping the restore point: it needs administrator rights.")
        else:
            ok, message = restore_point.create("Sifty debloat")
            (success if ok else warn)(
                "Restore point created." if ok else f"No restore point: {message}")

    report = tweaks.apply(chosen, dry_run=False)
    if output.json_enabled():
        output.emit(_report_payload(report))
    else:
        _print_result(report, "Applied")
        if report.done:
            console.print("[dim]Undo with `sifty debloat undo`.[/dim]")
    if restart_explorer and "explorer" in report.restart:
        explorer.restart()
    if report.failed:
        raise typer.Exit(1)


@app.command("undo")
def undo_cmd(
    ids: list[str] = typer.Argument(None, help="Tweak or app ids to undo (default: the last run)."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt."),
) -> None:
    """Put back what a debloat run changed, exactly as it was."""
    preview = tweaks.undo(ids=ids or None, dry_run=True)
    if not preview.done:
        warn("Nothing to undo." if not ids else "Nothing recorded to undo for those ids.")
        return
    console.print(f"Will restore: {', '.join(preview.done)}")
    if not confirm("Undo these changes?", assume_yes=yes):
        warn("Cancelled.")
        return
    report = tweaks.undo(ids=ids or None)
    if output.json_enabled():
        output.emit(_report_payload(report))
    else:
        _print_result(report, "Restored")
    if report.failed:
        raise typer.Exit(1)


# ---------------------------------------------------------------------------
# Apps
# ---------------------------------------------------------------------------

@apps_app.command("list")
def apps_list_cmd() -> None:
    """Show preinstalled apps Sifty can remove that are installed for you."""
    found = bloatware.installed()
    if output.json_enabled():
        output.emit([
            {"name": a.name, "label": a.label, "description": a.description,
             "version": p.version, "risk": a.risk, "reinstall": bool(a.store_id)}
            for a, p in found
        ])
        return
    if not found:
        success("None of the apps Sifty knows about are installed.")
        return
    table = Table(title=f"Removable apps ({len(found)})")
    table.add_column("Name", style="cyan", no_wrap=True)
    table.add_column("App")
    table.add_column("What it is")
    table.add_column("Undo", style="dim")
    for a, _ in found:
        label = a.label + (" [yellow](medium risk)[/yellow]" if a.risk != "low" else "")
        table.add_row(a.name, label, a.description,
                      "reinstalls" if a.store_id else "opens Store page")
    console.print(table)
    console.print("[dim]Remove with `sifty debloat apps remove <name...> --apply`.[/dim]")


@apps_app.command("remove")
def apps_remove_cmd(
    names: list[str] = typer.Argument(..., help="App names from `sifty debloat apps list`."),
    apply: bool = typer.Option(False, "--apply", help="Actually remove the apps."),
    yes: bool = typer.Option(False, "--yes", "-y", help="Skip the confirmation prompt."),
) -> None:
    """Remove apps for the current user. Dry-run unless --apply is given."""
    try:
        preview = bloatware.remove(names, dry_run=True)
    except ValueError as exc:
        error(str(exc))
        raise typer.Exit(1) from None
    if not apply:
        if output.json_enabled():
            output.emit(_report_payload(preview))
            return
        if preview.done:
            console.print(f"Would remove {len(preview.done)} app(s): {', '.join(preview.done)}")
        _print_skips(preview)
        console.print("[dim]Dry-run - nothing removed. Re-run with --apply to remove.[/dim]")
        return
    if not preview.done:
        console.print("Nothing to remove.")
        _print_skips(preview)
        return
    if not confirm(f"Remove {len(preview.done)} app(s) for your account?", assume_yes=yes):
        warn("Cancelled.")
        return
    report = bloatware.remove(names, dry_run=False)
    if output.json_enabled():
        output.emit(_report_payload(report))
    else:
        _print_result(report, "Removed")
        if report.done:
            console.print("[dim]Bring them back with `sifty debloat undo`.[/dim]")
    if report.failed:
        raise typer.Exit(1)
