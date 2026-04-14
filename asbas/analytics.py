"""Business analytics queries.

Phase 1 exposes the KPIs that a small business actually watches day to day.
More advanced predictions (seasonality, churn) can be layered on later by
reading from these same SQL queries.
"""

from __future__ import annotations

from typing import Optional

from .db import connect


def revenue_summary(days: int = 30) -> dict:
    with connect() as conn:
        row = conn.execute(
            "SELECT "
            "  COALESCE(SUM(amount), 0) AS revenue, "
            "  COUNT(*)                 AS paid_orders, "
            "  COALESCE(AVG(amount), 0) AS avg_order_value "
            "FROM orders WHERE status = 'paid' "
            "  AND paid_at >= datetime('now', ?)",
            (f"-{int(days)} days",),
        ).fetchone()
    return dict(row) if row else {"revenue": 0, "paid_orders": 0, "avg_order_value": 0}


def top_products(limit: int = 5, days: int = 30) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT product_name, COUNT(*) AS sold, SUM(amount) AS revenue "
            "FROM orders WHERE status = 'paid' "
            "  AND paid_at >= datetime('now', ?) "
            "GROUP BY product_name ORDER BY revenue DESC LIMIT ?",
            (f"-{int(days)} days", limit),
        ).fetchall()
    return [dict(r) for r in rows]


def top_customers(limit: int = 5) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT c.id, c.name, c.phone, c.tag, "
            "       COUNT(o.id)              AS order_count, "
            "       COALESCE(SUM(o.amount),0) AS total_spent "
            "FROM customers c "
            "LEFT JOIN orders o ON o.customer_id = c.id AND o.status = 'paid' "
            "GROUP BY c.id ORDER BY total_spent DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def funnel_counts() -> dict:
    with connect() as conn:
        rows = conn.execute(
            "SELECT tag, COUNT(*) AS n FROM customers GROUP BY tag"
        ).fetchall()
    result = {"prospek": 0, "closing": 0, "repeat": 0, "cold": 0}
    for r in rows:
        result[r["tag"]] = r["n"]
    return result


def ask(question: str) -> Optional[dict]:
    """A tiny natural-language shortcut for the owner.

    Phase 1 understands only a handful of patterns — good enough to power
    the /analytics Telegram command. A future version can hand this off to
    an LLM with tool-use over the same SQL helpers above.
    """
    q = question.lower()
    if any(w in q for w in ("revenue", "omzet", "profit", "income", "pendapatan")):
        return {"type": "revenue", "data": revenue_summary(30)}
    if any(w in q for w in ("top product", "laku", "paling laris", "best seller")):
        return {"type": "top_products", "data": top_products()}
    if any(w in q for w in ("loyal", "customer terbaik", "top customer")):
        return {"type": "top_customers", "data": top_customers()}
    if any(w in q for w in ("funnel", "prospek", "pipeline")):
        return {"type": "funnel", "data": funnel_counts()}
    return None
