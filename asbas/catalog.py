"""Product / service catalogue used by the sales funnel and quoting."""

from __future__ import annotations

from typing import Optional

from .db import connect


def add_product(
    *,
    name: str,
    price: float,
    sku: Optional[str] = None,
    category: Optional[str] = None,
    description: Optional[str] = None,
    currency: str = "IDR",
) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO products (sku, name, category, description, price, currency) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (sku, name, category, description, price, currency),
        )
        return cur.lastrowid


def update_product(product_id: int, **fields) -> None:
    allowed = {"name", "price", "sku", "category", "description", "currency", "active"}
    sets = {k: v for k, v in fields.items() if k in allowed}
    if not sets:
        return
    cols = ", ".join(f"{k} = ?" for k in sets)
    with connect() as conn:
        conn.execute(f"UPDATE products SET {cols} WHERE id = ?", (*sets.values(), product_id))


def list_products(active_only: bool = True) -> list[dict]:
    sql = "SELECT * FROM products"
    if active_only:
        sql += " WHERE active = 1"
    sql += " ORDER BY category, name"
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql).fetchall()]


def get_product(product_id: int) -> Optional[dict]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        return dict(row) if row else None


def format_catalogue_for_ai() -> str:
    """Return a compact plain-text catalogue to feed into the AI system prompt."""
    products = list_products()
    if not products:
        return "(Katalog kosong — belum ada produk/jasa yang didaftarkan.)"
    lines = []
    for p in products:
        price = f"{p['currency']} {p['price']:,.0f}"
        cat = f"[{p['category']}] " if p["category"] else ""
        desc = f" — {p['description']}" if p["description"] else ""
        lines.append(f"• {cat}{p['name']} ({price}){desc}")
    return "\n".join(lines)
