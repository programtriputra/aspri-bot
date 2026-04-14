"""Customer Relationship Management (CRM) layer.

Handles contacts, tagging, lead score, message history and simple
segmentation queries used by broadcast and analytics modules.
"""

from __future__ import annotations

from typing import Optional

from .db import connect

VALID_TAGS = {"prospek", "closing", "repeat", "cold"}


def upsert_customer(
    *,
    name: Optional[str] = None,
    phone: Optional[str] = None,
    telegram_id: Optional[int] = None,
    instagram: Optional[str] = None,
    email: Optional[str] = None,
    language: str = "id",
) -> int:
    """Create or update a customer, matching by phone or telegram_id.

    Returns the customer id.
    """
    if not (phone or telegram_id or instagram or email):
        raise ValueError("At least one identifier is required")

    with connect() as conn:
        row = None
        if phone:
            row = conn.execute("SELECT id FROM customers WHERE phone = ?", (phone,)).fetchone()
        if row is None and telegram_id:
            row = conn.execute(
                "SELECT id FROM customers WHERE telegram_id = ?", (telegram_id,)
            ).fetchone()

        if row:
            cid = row["id"]
            conn.execute(
                "UPDATE customers SET "
                "  name       = COALESCE(?, name), "
                "  phone      = COALESCE(?, phone), "
                "  telegram_id= COALESCE(?, telegram_id), "
                "  instagram  = COALESCE(?, instagram), "
                "  email      = COALESCE(?, email), "
                "  language   = COALESCE(?, language), "
                "  updated_at = datetime('now') "
                "WHERE id = ?",
                (name, phone, telegram_id, instagram, email, language, cid),
            )
            return cid

        cur = conn.execute(
            "INSERT INTO customers (name, phone, telegram_id, instagram, email, language) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (name, phone, telegram_id, instagram, email, language),
        )
        return cur.lastrowid


def get_customer(customer_id: int) -> Optional[dict]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
        return dict(row) if row else None


def find_by_phone(phone: str) -> Optional[dict]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM customers WHERE phone = ?", (phone,)).fetchone()
        return dict(row) if row else None


def find_by_telegram(telegram_id: int) -> Optional[dict]:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM customers WHERE telegram_id = ?", (telegram_id,)
        ).fetchone()
        return dict(row) if row else None


def set_tag(customer_id: int, tag: str) -> None:
    if tag not in VALID_TAGS:
        raise ValueError(f"Tag must be one of {VALID_TAGS}")
    with connect() as conn:
        conn.execute(
            "UPDATE customers SET tag = ?, updated_at = datetime('now') WHERE id = ?",
            (tag, customer_id),
        )


def set_lead_score(customer_id: int, score: int) -> None:
    score = max(0, min(100, int(score)))
    with connect() as conn:
        conn.execute(
            "UPDATE customers SET lead_score = ?, updated_at = datetime('now') WHERE id = ?",
            (score, customer_id),
        )


def add_note(customer_id: int, note: str) -> None:
    with connect() as conn:
        existing = conn.execute(
            "SELECT notes FROM customers WHERE id = ?", (customer_id,)
        ).fetchone()
        combined = (existing["notes"] + "\n" if existing and existing["notes"] else "") + note
        conn.execute(
            "UPDATE customers SET notes = ?, updated_at = datetime('now') WHERE id = ?",
            (combined, customer_id),
        )


def log_message(
    customer_id: int,
    *,
    channel: str,
    direction: str,
    content: str,
    intent: Optional[str] = None,
) -> int:
    if direction not in {"in", "out"}:
        raise ValueError("direction must be 'in' or 'out'")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO messages (customer_id, channel, direction, content, intent) "
            "VALUES (?, ?, ?, ?, ?)",
            (customer_id, channel, direction, content, intent),
        )
        return cur.lastrowid


def recent_messages(customer_id: int, limit: int = 20) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM messages WHERE customer_id = ? "
            "ORDER BY id DESC LIMIT ?",
            (customer_id, limit),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]


def segment(tag: Optional[str] = None, min_score: int = 0) -> list[dict]:
    """Return customers matching a simple segment filter."""
    sql = "SELECT * FROM customers WHERE lead_score >= ?"
    params: list = [min_score]
    if tag:
        sql += " AND tag = ?"
        params.append(tag)
    sql += " ORDER BY lead_score DESC, updated_at DESC"
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def list_customers(limit: int = 50) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM customers ORDER BY updated_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]
