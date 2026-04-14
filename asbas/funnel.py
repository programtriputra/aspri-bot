"""Smart sales funnel.

The funnel drives a customer from first contact to closed order:

    greet → qualify → recommend → quote → follow_up → closed

Each state produces a suggested AI reply. The module is channel-agnostic so
it works whether the customer messages via Telegram, WhatsApp or Instagram.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Optional

from . import catalog, crm
from .intent import IntentResult

logger = logging.getLogger(__name__)

STATES = ["greet", "qualify", "recommend", "quote", "follow_up", "closed"]


FUNNEL_SYSTEM_PROMPT = """\
You are an AI sales assistant for a service business. Your job is to turn
conversations into closed deals while staying warm, honest and helpful.

Principles:
  1. Match the user's language (Indonesian or English).
  2. Ask ONE qualifying question at a time until you understand their need.
  3. Recommend the best-fit item from the catalogue, never invent products.
  4. When the customer is ready, quote a clear price and propose next steps.
  5. If the customer is not ready, schedule a polite follow-up.
  6. Never promise features that are not in the catalogue.
  7. Keep replies under 90 words unless the customer asks for detail.

Current catalogue:
{catalogue}
"""


@dataclass
class FunnelContext:
    customer_id: int
    state: str
    intent: IntentResult
    history: list[dict]

    def next_state(self) -> str:
        if self.intent.intent == "payment_proof":
            return "closed"
        if self.intent.intent == "ready_to_buy":
            return "quote"
        if self.intent.intent == "ask_price":
            return "quote"
        if self.intent.intent == "ask_info":
            return "recommend"
        if self.intent.intent == "greeting":
            return "qualify"
        if self.intent.intent == "follow_up":
            return "follow_up"
        return "qualify"


def build_prompt(ctx: FunnelContext, user_message: str) -> str:
    catalogue = catalog.format_catalogue_for_ai()
    history_lines = []
    for m in ctx.history[-8:]:
        role = "Customer" if m["direction"] == "in" else "Assistant"
        history_lines.append(f"{role}: {m['content']}")
    history_block = "\n".join(history_lines) if history_lines else "(no prior messages)"

    return (
        FUNNEL_SYSTEM_PROMPT.format(catalogue=catalogue)
        + "\n\n"
        + f"Conversation so far:\n{history_block}\n\n"
        + f"Current funnel state: {ctx.state}\n"
        + f"Detected intent: {ctx.intent.intent} (score {ctx.intent.lead_score})\n\n"
        + f"Customer: {user_message}\nAssistant:"
    )


def run_turn(
    *,
    customer_id: int,
    channel: str,
    user_message: str,
    intent_result: IntentResult,
    llm_call: Callable[[str], str],
    current_state: str = "greet",
) -> tuple[str, str]:
    """Run a single funnel turn.

    Returns a tuple of ``(reply, new_state)``. The function logs both the
    incoming and outgoing messages into the CRM history and updates the
    customer's lead score.
    """
    ctx = FunnelContext(
        customer_id=customer_id,
        state=current_state,
        intent=intent_result,
        history=crm.recent_messages(customer_id, limit=10),
    )
    crm.log_message(
        customer_id,
        channel=channel,
        direction="in",
        content=user_message,
        intent=intent_result.intent,
    )

    prompt = build_prompt(ctx, user_message)
    try:
        reply = llm_call(prompt).strip()
    except Exception as e:
        logger.error(f"Funnel LLM failed: {e}")
        reply = _fallback_reply(ctx.intent.language)

    crm.log_message(customer_id, channel=channel, direction="out", content=reply)

    # Update lead score + tag based on intent movement.
    if intent_result.lead_score:
        crm.set_lead_score(customer_id, intent_result.lead_score)
    if intent_result.intent == "payment_proof":
        crm.set_tag(customer_id, "closing")
    elif intent_result.is_serious():
        crm.set_tag(customer_id, "prospek")

    return reply, ctx.next_state()


def _fallback_reply(lang: str) -> str:
    if lang == "en":
        return (
            "Thanks for reaching out! Our assistant is temporarily offline — "
            "we'll get back to you shortly with more details."
        )
    return (
        "Terima kasih sudah menghubungi kami! Asisten kami sedang sibuk, "
        "tim akan segera membalas dengan info lebih lengkap."
    )
