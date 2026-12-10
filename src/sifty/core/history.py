"""Run history + trashed-item ledger, backed by SQLite.

Records each applied clean (what ran, when, how much was freed) so the TUI can
show reports, and stores the original paths of trashed items so an "undo last
clean" can restore them from the Recycle Bin. Debloat runs also store a
snapshot of every setting they change, so they can be put back exactly. Lives at
``%APPDATA%\\sifty\\history.db``.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from ..infra.config import app_data_dir
from .models import Run

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    bytes_freed INTEGER NOT NULL DEFAULT 0,
    items INTEGER NOT NULL DEFAULT 0,
    success INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS trashed_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    original_path TEXT NOT NULL,
    restored INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tweak_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    tweak_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    target TEXT NOT NULL,
    prior TEXT,
    restored INTEGER NOT NULL DEFAULT 0
);
"""


def db_path() -> Path:
    return app_data_dir() / "history.db"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(db_path())
    conn.executescript(_SCHEMA)
    return conn


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def record_clean(
    action: str,
    detail: str,
    bytes_freed: int,
    items: int,
    trashed_paths: list[Path] | None = None,
    *,
    success: bool = True,
) -> int:
    """Record one applied run + its trashed paths. Returns the run id."""
    conn = _connect()
    try:
        cur = conn.execute(
            "INSERT INTO runs (ts, action, detail, bytes_freed, items, success) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (_now(), action, detail, bytes_freed, items, int(success)),
        )
        run_id = cur.lastrowid
        if trashed_paths:
            conn.executemany(
                "INSERT INTO trashed_items (run_id, original_path) VALUES (?, ?)",
                [(run_id, str(p)) for p in trashed_paths],
            )
        conn.commit()
        return int(run_id)
    finally:
        conn.close()


def _row_to_run(row) -> Run:
    return Run(
        id=row[0], ts=row[1], action=row[2], detail=row[3],
        bytes_freed=row[4], items=row[5], success=bool(row[6]), restorable=row[7],
    )


_SELECT = """
SELECT r.id, r.ts, r.action, r.detail, r.bytes_freed, r.items, r.success,
       (SELECT COUNT(*) FROM trashed_items t
        WHERE t.run_id = r.id AND t.restored = 0) AS restorable
FROM runs r
"""


def recent_runs(limit: int = 20) -> list[Run]:
    conn = _connect()
    try:
        rows = conn.execute(_SELECT + " ORDER BY r.id DESC LIMIT ?", (limit,)).fetchall()
        return [_row_to_run(r) for r in rows]
    finally:
        conn.close()


def summary() -> dict:
    conn = _connect()
    try:
        runs, total_bytes, total_items = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(bytes_freed), 0), COALESCE(SUM(items), 0) FROM runs"
        ).fetchone()
        return {"runs": runs, "bytes_freed": total_bytes, "items": total_items}
    finally:
        conn.close()


def last_restorable_run() -> Run | None:
    """The most recent run that still has un-restored trashed items."""
    conn = _connect()
    try:
        row = conn.execute(
            _SELECT + " WHERE restorable > 0 ORDER BY r.id DESC LIMIT 1"
        ).fetchone()
        return _row_to_run(row) if row else None
    finally:
        conn.close()


def items_to_restore(run_id: int) -> list[tuple[int, str]]:
    """(item_id, original_path) for un-restored items of a run."""
    conn = _connect()
    try:
        return [
            (r[0], r[1])
            for r in conn.execute(
                "SELECT id, original_path FROM trashed_items "
                "WHERE run_id = ? AND restored = 0",
                (run_id,),
            ).fetchall()
        ]
    finally:
        conn.close()


def mark_restored(item_ids: list[int]) -> None:
    if not item_ids:
        return
    conn = _connect()
    try:
        conn.executemany(
            "UPDATE trashed_items SET restored = 1 WHERE id = ?",
            [(i,) for i in item_ids],
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Debloat snapshots: the prior state of everything a debloat run changed
# ---------------------------------------------------------------------------

def start_run(action: str, detail: str) -> int:
    """Open a run before making changes, so snapshots can point at it."""
    return record_clean(action, detail, 0, 0, [])


def finish_run(run_id: int, items: int, *, success: bool) -> None:
    conn = _connect()
    try:
        conn.execute("UPDATE runs SET items = ?, success = ? WHERE id = ?",
                     (items, int(success), run_id))
        conn.commit()
    finally:
        conn.close()


def add_snapshot(run_id: int, tweak_id: str, kind: str, target: dict,
                 prior: object) -> int:
    """Store what a setting was before a change. ``prior`` None means absent."""
    conn = _connect()
    try:
        cur = conn.execute(
            "INSERT INTO tweak_snapshots (run_id, tweak_id, kind, target, prior) "
            "VALUES (?, ?, ?, ?, ?)",
            (run_id, tweak_id, kind, json.dumps(target),
             None if prior is None else json.dumps(prior)),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def _snapshot_rows(where: str, params: tuple) -> list[dict]:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT id, run_id, tweak_id, kind, target, prior FROM tweak_snapshots "
            f"WHERE restored = 0 AND {where} ORDER BY id DESC", params,
        ).fetchall()
    finally:
        conn.close()
    return [
        {"id": r[0], "run_id": r[1], "tweak_id": r[2], "kind": r[3],
         "target": json.loads(r[4]), "prior": None if r[5] is None else json.loads(r[5])}
        for r in rows
    ]


def snapshots_for_run(run_id: int) -> list[dict]:
    """Un-restored snapshots of a run, newest first (the order to undo them in)."""
    return _snapshot_rows("run_id = ?", (run_id,))


def snapshots_for_ids(tweak_ids: list[str]) -> list[dict]:
    """Un-restored snapshots for the given tweak/app ids across runs, newest first."""
    if not tweak_ids:
        return []
    marks = ",".join("?" * len(tweak_ids))
    return _snapshot_rows(f"tweak_id IN ({marks})", tuple(tweak_ids))


def last_snapshot_run() -> int | None:
    """The most recent run that still has un-restored snapshots."""
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT MAX(run_id) FROM tweak_snapshots WHERE restored = 0"
        ).fetchone()
        return row[0] if row and row[0] is not None else None
    finally:
        conn.close()


def mark_snapshots_restored(snapshot_ids: list[int]) -> None:
    if not snapshot_ids:
        return
    conn = _connect()
    try:
        conn.executemany("UPDATE tweak_snapshots SET restored = 1 WHERE id = ?",
                         [(i,) for i in snapshot_ids])
        conn.commit()
    finally:
        conn.close()
