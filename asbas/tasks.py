"""Task and project management module.

When an order is marked paid, a task should automatically be created and
assigned. Staff can then update the status via Telegram commands. Overdue
detection is exposed so a scheduler can push reminders.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from .db import connect

VALID_STATUS = {"pending", "in_progress", "done", "cancelled"}
VALID_PRIORITY = {"urgent", "high", "normal", "low"}


def create_task(
    *,
    title: str,
    description: Optional[str] = None,
    order_id: Optional[int] = None,
    assignee: Optional[str] = None,
    priority: str = "normal",
    deadline_hours: Optional[int] = None,
) -> int:
    if priority not in VALID_PRIORITY:
        raise ValueError(f"priority must be one of {VALID_PRIORITY}")
    deadline = None
    if deadline_hours:
        deadline = (datetime.utcnow() + timedelta(hours=deadline_hours)).isoformat(timespec="seconds")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO tasks (order_id, title, description, assignee, priority, deadline) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (order_id, title, description, assignee, priority, deadline),
        )
        return cur.lastrowid


def update_status(task_id: int, status: str) -> None:
    if status not in VALID_STATUS:
        raise ValueError(f"status must be one of {VALID_STATUS}")
    with connect() as conn:
        conn.execute(
            "UPDATE tasks SET status = ?, updated_at = datetime('now') WHERE id = ?",
            (status, task_id),
        )


def assign(task_id: int, assignee: str) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE tasks SET assignee = ?, updated_at = datetime('now') WHERE id = ?",
            (assignee, task_id),
        )


def list_tasks(
    status: Optional[str] = None,
    assignee: Optional[str] = None,
    limit: int = 50,
) -> list[dict]:
    sql = "SELECT * FROM tasks WHERE 1 = 1"
    params: list = []
    if status:
        sql += " AND status = ?"
        params.append(status)
    if assignee:
        sql += " AND assignee = ?"
        params.append(assignee)
    sql += (
        " ORDER BY "
        "  CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 "
        "                WHEN 'normal' THEN 2 ELSE 3 END, "
        "  COALESCE(deadline, '9999') ASC "
        "LIMIT ?"
    )
    params.append(limit)
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def overdue() -> list[dict]:
    now = datetime.utcnow().isoformat(timespec="seconds")
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM tasks WHERE status NOT IN ('done', 'cancelled') "
            "AND deadline IS NOT NULL AND deadline < ?",
            (now,),
        ).fetchall()
        return [dict(r) for r in rows]
