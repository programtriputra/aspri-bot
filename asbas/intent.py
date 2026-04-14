"""AI-based intent classification and lead scoring.

Uses Gemini (primary) via a JSON-mode prompt to classify incoming messages
into a small set of intents and assign a lead score 0-100. Falls back to
cheap keyword heuristics if the LLM is unavailable so the bot never blocks.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Callable, Optional

logger = logging.getLogger(__name__)

INTENTS = [
    "greeting",
    "ask_price",
    "ask_info",
    "ready_to_buy",
    "complaint",
    "follow_up",
    "payment_proof",
    "small_talk",
    "other",
]

SERIOUS_INTENTS = {"ask_price", "ready_to_buy", "payment_proof"}


@dataclass
class IntentResult:
    intent: str
    confidence: float
    lead_score: int
    language: str
    summary: str

    def is_serious(self) -> bool:
        return self.intent in SERIOUS_INTENTS or self.lead_score >= 60


_CLASSIFY_PROMPT = """\
You are an intent classifier for a sales chatbot.
Return ONLY a compact JSON object with these keys:
  intent      — one of {intents}
  confidence  — float 0.0 to 1.0
  lead_score  — integer 0-100, higher = more likely to buy soon
  language    — "id" or "en"
  summary     — one short sentence describing the customer need

Message: ```{message}```

JSON:"""


def _heuristic(message: str) -> IntentResult:
    m = message.lower()
    intent = "other"
    score = 10
    if re.search(r"\b(harga|price|berapa|biaya|cost|rate)\b", m):
        intent, score = "ask_price", 55
    elif re.search(r"\b(order|pesan|beli|book|jadi|oke|deal|sepakat)\b", m):
        intent, score = "ready_to_buy", 80
    elif re.search(r"\b(transfer|bukti|bayar|paid|lunas)\b", m):
        intent, score = "payment_proof", 90
    elif re.search(r"\b(komplain|refund|kecewa|lambat|error)\b", m):
        intent, score = "complaint", 40
    elif re.search(r"\b(hai|halo|hi|hello|assalamu)\b", m):
        intent, score = "greeting", 15
    lang = "en" if re.search(r"\b(the|is|are|price|hello)\b", m) else "id"
    return IntentResult(
        intent=intent,
        confidence=0.4,
        lead_score=score,
        language=lang,
        summary=message[:80],
    )


def classify(
    message: str,
    *,
    llm_call: Optional[Callable[[str], str]] = None,
) -> IntentResult:
    """Classify an inbound customer message.

    Parameters
    ----------
    message:
        The raw user message.
    llm_call:
        A callable that takes a prompt string and returns a text completion.
        If omitted or it raises, the function falls back to a keyword heuristic.
    """
    if not message or not message.strip():
        return IntentResult("other", 0.0, 0, "id", "")

    if llm_call is None:
        return _heuristic(message)

    prompt = _CLASSIFY_PROMPT.format(intents=", ".join(INTENTS), message=message.strip())
    try:
        raw = llm_call(prompt)
    except Exception as e:
        logger.warning(f"Intent LLM failed, falling back to heuristic: {e}")
        return _heuristic(message)

    # Extract JSON even if the model wrapped it in markdown fences.
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        logger.warning(f"Intent LLM did not return JSON: {raw[:120]}")
        return _heuristic(message)

    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError as e:
        logger.warning(f"Intent JSON parse failed: {e}")
        return _heuristic(message)

    intent = data.get("intent", "other")
    if intent not in INTENTS:
        intent = "other"
    return IntentResult(
        intent=intent,
        confidence=float(data.get("confidence", 0.5) or 0.5),
        lead_score=int(data.get("lead_score", 0) or 0),
        language=str(data.get("language", "id") or "id")[:2],
        summary=str(data.get("summary", ""))[:200],
    )
