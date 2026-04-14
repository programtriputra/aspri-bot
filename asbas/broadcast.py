"""Broadcast & retargeting engine.

Given a customer segment and a sender function, this module fans a message
out to every matching customer and records the result. The sender function
is injected so the module stays channel-agnostic.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

from . import crm
from .db import connect

logger = logging.getLogger(__name__)


def run_broadcast(
    *,
    message: str,
    channel: str,
    sender: Callable[[str, str], dict],
    tag: Optional[str] = None,
    min_score: int = 0,
    title: str = "",
) -> dict:
    """Send ``message`` to every customer matching the segment.

    Parameters
    ----------
    sender:
        Callable ``(target, message) -> {"status": bool, ...}``. For WhatsApp
        you can pass ``send_whatsapp`` from bot.py directly.
    """
    customers = crm.segment(tag=tag, min_score=min_score)
    sent = 0
    failed = 0
    for c in customers:
        target = c.get("phone") if channel == "whatsapp" else c.get("telegram_id")
        if not target:
            failed += 1
            continue
        try:
            result = sender(str(target), message)
            if result.get("status"):
                sent += 1
                crm.log_message(c["id"], channel=channel, direction="out", content=message)
            else:
                failed += 1
        except Exception as e:
            logger.error(f"Broadcast send to {target} failed: {e}")
            failed += 1

    with connect() as conn:
        conn.execute(
            "INSERT INTO broadcasts (title, message, channel, segment, sent_count, failed_count) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (title, message, channel, f"tag={tag};min_score={min_score}", sent, failed),
        )
    return {"sent": sent, "failed": failed, "total": len(customers)}
