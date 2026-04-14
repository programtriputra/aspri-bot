"""Telegram command handlers that expose ASBAS to the bot owner.

These handlers are thin wrappers over the domain modules. They follow the
same style as the original bot.py so wiring them up inside ``main()`` is a
one-liner per command.
"""

from __future__ import annotations

import logging
import os
from typing import Callable, Optional

from telegram import Update
from telegram.ext import ContextTypes

from . import analytics, broadcast, catalog, crm, funnel, intent, invoice, tasks

logger = logging.getLogger(__name__)


def _owner_ids() -> set[int]:
    raw = os.environ.get("ASBAS_OWNER_IDS", "")
    out = set()
    for piece in raw.split(","):
        piece = piece.strip()
        if piece.isdigit():
            out.add(int(piece))
    return out


def _is_owner(update: Update) -> bool:
    owners = _owner_ids()
    if not owners:
        return True  # no owner list configured → open for everyone
    return bool(update.effective_user and update.effective_user.id in owners)


async def _deny(update: Update) -> None:
    await update.message.reply_text("⛔ Perintah ini hanya untuk owner.")


# ── Catalogue commands ───────────────────────────────────────────────────────
async def cmd_add_product(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner(update):
        return await _deny(update)
    if len(context.args) < 2:
        await update.message.reply_text(
            "Cara pakai:\n`/addproduct <harga> <nama produk>`\n"
            "Contoh: `/addproduct 500000 Website Landing Page`",
            parse_mode="Markdown",
        )
        return
    try:
        price = float(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ Harga harus berupa angka.")
        return
    name = " ".join(context.args[1:])
    pid = catalog.add_product(name=name, price=price)
    await update.message.reply_text(
        f"✅ Produk ditambahkan (id {pid}):\n• {name} — Rp {price:,.0f}"
    )


async def cmd_catalog(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    products = catalog.list_products()
    if not products:
        await update.message.reply_text("📭 Katalog masih kosong. Tambahkan dengan /addproduct.")
        return
    lines = ["🛍 *Katalog Produk/Jasa*", ""]
    for p in products:
        lines.append(f"`{p['id']:>3}` — {p['name']}  ·  Rp {p['price']:,.0f}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# ── CRM commands ─────────────────────────────────────────────────────────────
async def cmd_customers(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner(update):
        return await _deny(update)
    rows = crm.list_customers(limit=20)
    if not rows:
        await update.message.reply_text("📭 Belum ada customer.")
        return
    lines = ["👥 *Customer Terbaru*", ""]
    for c in rows:
        name = c["name"] or c["phone"] or f"tg:{c['telegram_id']}"
        lines.append(f"`{c['id']:>3}` · {name} · {c['tag']} · score {c['lead_score']}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def cmd_tag(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner(update):
        return await _deny(update)
    if len(context.args) != 2:
        await update.message.reply_text(
            "Cara pakai: `/tag <customer_id> <prospek|closing|repeat|cold>`",
            parse_mode="Markdown",
        )
        return
    try:
        cid = int(context.args[0])
        crm.set_tag(cid, context.args[1])
    except ValueError as e:
        await update.message.reply_text(f"❌ {e}")
        return
    await update.message.reply_text(f"✅ Customer {cid} tag di-update jadi {context.args[1]}.")


# ── Invoice commands ─────────────────────────────────────────────────────────
async def cmd_invoice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner(update):
        return await _deny(update)
    if len(context.args) < 3:
        await update.message.reply_text(
            "Cara pakai:\n`/invoice <customer_id> <jumlah> <nama produk>`",
            parse_mode="Markdown",
        )
        return
    try:
        cid = int(context.args[0])
        amount = float(context.args[1])
    except ValueError:
        await update.message.reply_text("❌ customer_id dan jumlah harus angka.")
        return
    name = " ".join(context.args[2:])
    oid = invoice.create_order(customer_id=cid, product_name=name, amount=amount)
    text = invoice.render_invoice(oid)
    # Auto-create delivery task
    tasks.create_task(
        title=f"Kerjakan: {name}",
        order_id=oid,
        priority="high",
        deadline_hours=48,
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def cmd_mark_paid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner(update):
        return await _deny(update)
    if not context.args:
        await update.message.reply_text("Cara pakai: `/paid <order_id> [metode]`", parse_mode="Markdown")
        return
    try:
        oid = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ order_id harus angka.")
        return
    method = context.args[1] if len(context.args) > 1 else ""
    invoice.mark_paid(oid, method=method)
    await update.message.reply_text(f"✅ Order {oid} ditandai PAID.")


# ── Task commands ────────────────────────────────────────────────────────────
async def cmd_tasks(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner(update):
        return await _deny(update)
    rows = tasks.list_tasks(status="pending") + tasks.list_tasks(status="in_progress")
    if not rows:
        await update.message.reply_text("🎉 Tidak ada task pending.")
        return
    lines = ["📋 *Task Aktif*", ""]
    for t in rows:
        marker = {"urgent": "🔥", "high": "⚡", "normal": "·", "low": "·"}[t["priority"]]
        dl = f" · due {t['deadline'][:10]}" if t.get("deadline") else ""
        lines.append(f"{marker} `{t['id']:>3}` {t['title']} — {t['status']}{dl}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def cmd_task_done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner(update):
        return await _deny(update)
    if not context.args:
        await update.message.reply_text("Cara pakai: `/done <task_id>`", parse_mode="Markdown")
        return
    try:
        tasks.update_status(int(context.args[0]), "done")
    except ValueError as e:
        await update.message.reply_text(f"❌ {e}")
        return
    await update.message.reply_text(f"✅ Task {context.args[0]} selesai.")


# ── Analytics command ───────────────────────────────────────────────────────
async def cmd_analytics(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner(update):
        return await _deny(update)
    rev = analytics.revenue_summary(30)
    fc = analytics.funnel_counts()
    top = analytics.top_products(limit=3)
    lines = [
        "📊 *Business Snapshot (30 hari)*",
        "",
        f"💰 Omzet      : Rp {rev['revenue']:,.0f}",
        f"🧾 Order paid : {rev['paid_orders']}",
        f"📈 AOV        : Rp {rev['avg_order_value']:,.0f}",
        "",
        "*Funnel:*",
        f"  • prospek {fc['prospek']} · closing {fc['closing']} · repeat {fc['repeat']} · cold {fc['cold']}",
    ]
    if top:
        lines += ["", "*Top produk:*"]
        for p in top:
            lines.append(f"  • {p['product_name']} — {p['sold']}x · Rp {p['revenue']:,.0f}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


# ── Broadcast command ───────────────────────────────────────────────────────
def make_broadcast_handler(sender: Callable[[str, str], dict]):
    async def cmd_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not _is_owner(update):
            return await _deny(update)
        if not context.args:
            await update.message.reply_text(
                "Cara pakai:\n`/broadcast <tag> <pesan>`\n"
                "Tag: prospek | closing | repeat | cold",
                parse_mode="Markdown",
            )
            return
        tag = context.args[0]
        message = " ".join(context.args[1:]).strip()
        if not message:
            await update.message.reply_text("❌ Pesan tidak boleh kosong.")
            return
        if tag not in crm.VALID_TAGS:
            await update.message.reply_text(f"❌ Tag harus salah satu dari: {', '.join(crm.VALID_TAGS)}")
            return
        result = broadcast.run_broadcast(
            message=message, channel="whatsapp", sender=sender, tag=tag,
        )
        await update.message.reply_text(
            f"📣 Broadcast selesai\n• terkirim: {result['sent']}\n"
            f"• gagal: {result['failed']}\n• total segmen: {result['total']}"
        )
    return cmd_broadcast


# ── Sales funnel auto-reply ─────────────────────────────────────────────────
def make_sales_handler(llm_call: Callable[[str], str]):
    """Return a Telegram message handler that routes text through the funnel.

    This is the 'smart brain' the owner can wire up alongside (or instead of)
    the original generic chat handler. It classifies intent, persists a CRM
    row for the sender, and produces a funnel-aware reply.
    """

    async def handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        text = update.message.text or ""
        if not text.strip():
            return

        cid = crm.upsert_customer(
            name=user.first_name,
            telegram_id=user.id,
        )
        await update.message.chat.send_action("typing")

        intent_result = intent.classify(text, llm_call=llm_call)
        try:
            reply, _ = funnel.run_turn(
                customer_id=cid,
                channel="telegram",
                user_message=text,
                intent_result=intent_result,
                llm_call=llm_call,
            )
        except Exception as e:
            logger.error(f"Funnel turn failed: {e}")
            reply = "Maaf, terjadi kendala sesaat. Tim kami akan segera membalas."

        for i in range(0, len(reply), 4096):
            await update.message.reply_text(reply[i:i + 4096])

    return handler
