"""Invoice, quotation and document generator.

Generates plain-text documents that can be pasted into WhatsApp / Telegram,
and also persists an order row so analytics and task modules can pick it up.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from . import crm
from .db import connect


BRAND_NAME = "ASBAS"


def _format_currency(amount: float, currency: str = "IDR") -> str:
    if currency == "IDR":
        return f"Rp {amount:,.0f}"
    return f"{currency} {amount:,.2f}"


def create_order(
    *,
    customer_id: int,
    product_name: str,
    amount: float,
    product_id: Optional[int] = None,
    currency: str = "IDR",
    note: Optional[str] = None,
) -> int:
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO orders (customer_id, product_id, product_name, amount, currency, note) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (customer_id, product_id, product_name, amount, currency, note),
        )
        return cur.lastrowid


def mark_paid(order_id: int, *, method: str = "", ref: str = "") -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE orders SET status = 'paid', payment_method = ?, payment_ref = ?, "
            "paid_at = datetime('now') WHERE id = ?",
            (method, ref, order_id),
        )
        row = conn.execute("SELECT customer_id FROM orders WHERE id = ?", (order_id,)).fetchone()
    if row:
        crm.set_tag(row["customer_id"], "closing")


def get_order(order_id: int) -> Optional[dict]:
    with connect() as conn:
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        return dict(row) if row else None


def render_invoice(order_id: int) -> str:
    order = get_order(order_id)
    if not order:
        return "(Order tidak ditemukan)"
    customer = crm.get_customer(order["customer_id"]) or {}
    issued = datetime.utcnow().strftime("%d %b %Y")
    lines = [
        f"🧾 *INVOICE — {BRAND_NAME}*",
        f"No. Invoice : INV-{order['id']:06d}",
        f"Tanggal     : {issued}",
        "",
        f"Kepada      : {customer.get('name') or 'Pelanggan'}",
        f"Kontak      : {customer.get('phone') or customer.get('email') or '-'}",
        "",
        "Rincian:",
        f"  • {order['product_name']}",
        f"    {_format_currency(order['amount'], order['currency'])}",
        "",
        f"Total       : {_format_currency(order['amount'], order['currency'])}",
        f"Status      : {order['status'].upper()}",
    ]
    if order.get("note"):
        lines += ["", f"Catatan: {order['note']}"]
    lines += ["", "Terima kasih atas kepercayaan Anda 🙏"]
    return "\n".join(lines)


def render_quotation(
    *,
    customer_id: int,
    items: list[dict],
    valid_days: int = 7,
    currency: str = "IDR",
) -> str:
    """Render a quotation from a list of ``{name, price, qty?}`` dicts."""
    customer = crm.get_customer(customer_id) or {}
    issued = datetime.utcnow().strftime("%d %b %Y")
    total = 0.0
    body_lines = []
    for idx, item in enumerate(items, 1):
        qty = int(item.get("qty", 1))
        subtotal = float(item["price"]) * qty
        total += subtotal
        body_lines.append(
            f"  {idx}. {item['name']} × {qty} — {_format_currency(subtotal, currency)}"
        )
    lines = [
        f"📄 *PENAWARAN — {BRAND_NAME}*",
        f"Tanggal   : {issued}",
        f"Berlaku   : {valid_days} hari",
        "",
        f"Kepada    : {customer.get('name') or 'Pelanggan'}",
        "",
        "Rincian:",
        *body_lines,
        "",
        f"TOTAL     : {_format_currency(total, currency)}",
        "",
        "Balas pesan ini dengan 'OKE' untuk melanjutkan pesanan.",
    ]
    return "\n".join(lines)
