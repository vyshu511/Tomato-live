"""Support agent. A model (or keyword rules) picks TOOLS; the reply is built only from tool
results, so no status, time or reason can be invented."""
import logging

import httpx
from sqlalchemy import func, select

from .. import config
from ..db import SessionLocal
from ..models import Offer, Order, utcnow
from . import tracking

log = logging.getLogger("tomato")

TEXT = {
    "PAYMENT_PENDING": "payment has not been confirmed yet",
    "RESTAURANT_NOT_ACCEPTED": "the restaurant has not accepted the order yet",
    "KITCHEN_PREPARATION": "the kitchen is taking longer than usual",
    "NO_RIDER_AVAILABLE": "no rider has been available nearby",
    "AWAITING_RIDER_RESPONSE": "we are waiting for a rider to accept it",
    "PICKUP_DELAY": "the rider has not picked it up yet",
    "RIDER_SIGNAL_LOST": "we have no recent location from the rider",
    "TRANSIT_DELAY": "the trip to you is taking longer than expected",
}
STATUS_TEXT = {
    "PLACED": "has been placed", "ACCEPTED": "is being prepared",
    "READY": "is ready at the restaurant", "PICKED_UP": "has been picked up and is on the way",
    "DELIVERED": "has been delivered", "CANCELLED": "was cancelled",
}


def _minutes_since(moment) -> float:
    return (utcnow() - moment).total_seconds() / 60 if moment else 0


def get_order_status(order_id: str) -> dict:
    with SessionLocal() as db:
        o = db.get(Order, order_id)
        return {"status": o.status, "paid": o.paid, "rider_assigned": o.rider_id is not None,
                "refund_required": o.refund_required}


def get_rider_location(order_id: str) -> dict:
    snap = tracking.snapshot(order_id)
    return {"rider": snap["rider"], "eta_minutes": snap["eta_minutes"]}


def classify_delay(order_id: str) -> dict:
    """Delay rules (minutes): pay/accept 5, kitchen 20, rider search 2, pickup 15, trip 30."""
    with SessionLocal() as db:
        o = db.get(Order, order_id)
        offers, live = 0, 0
        if o.status == "READY" and not o.rider_id:
            offers = db.scalar(select(func.count()).select_from(Offer)
                               .where(Offer.order_id == o.id))
            live = db.scalar(select(func.count()).select_from(Offer).where(
                Offer.order_id == o.id, Offer.status == "OFFERED", Offer.expires_at > utcnow()))
    reason = None
    lost = bool(o.rider_id) and get_rider_location(order_id)["rider"] is None
    if o.status == "PLACED" and _minutes_since(o.created_at) > 5:
        reason = "PAYMENT_PENDING" if not o.paid else "RESTAURANT_NOT_ACCEPTED"
    elif o.status == "ACCEPTED" and _minutes_since(o.accepted_at) > 20:
        reason = "KITCHEN_PREPARATION"
    elif o.status == "READY" and not o.rider_id and _minutes_since(o.ready_at) > 2:
        reason = "AWAITING_RIDER_RESPONSE" if live else "NO_RIDER_AVAILABLE"
    elif o.status in ("READY", "PICKED_UP") and lost:
        reason = "RIDER_SIGNAL_LOST"
    elif o.status == "READY" and o.rider_id and _minutes_since(o.ready_at) > 15:
        reason = "PICKUP_DELAY"
    elif o.status == "PICKED_UP" and _minutes_since(o.picked_up_at) > 30:
        reason = "TRANSIT_DELAY"
    return {"delayed": reason is not None, "reason": reason, "offers_made": offers}


TOOLS = {f.__name__: f for f in (get_order_status, get_rider_location, classify_delay)}
DESCRIPTIONS = {
    "get_order_status": "Current status and payment state of the customer's order",
    "get_rider_location": "Rider's live location and ETA for the order",
    "classify_delay": "Whether the order is delayed and why",
}


def _llm_pick(question: str) -> list[str] | None:
    """Ask the model which tools to call. It supplies no ids and writes no facts."""
    if not config.ANTHROPIC_API_KEY:
        return None
    try:
        res = httpx.post(
            "https://api.anthropic.com/v1/messages", timeout=8,
            headers={"x-api-key": config.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01"},
            json={"model": config.LLM_MODEL, "max_tokens": 300, "tool_choice": {"type": "any"},
                  "system": "Call the tools needed to answer the food delivery customer.",
                  "tools": [{"name": n, "description": d,
                             "input_schema": {"type": "object", "properties": {}}}
                            for n, d in DESCRIPTIONS.items()],
                  "messages": [{"role": "user", "content": question}]})
        res.raise_for_status()
        picked = [b["name"] for b in res.json()["content"]
                  if b.get("type") == "tool_use" and b.get("name") in TOOLS]
        return list(dict.fromkeys(picked)) or None
    except Exception:
        log.warning("LLM unavailable, using rules", exc_info=True)
        return None


def _rule_pick(question: str) -> list[str]:
    q = question.lower()
    picked = []
    if any(w in q for w in ("why", "late", "delay", "long", "slow")):
        picked.append("classify_delay")
    if any(w in q for w in ("where", "when", "eta", "rider", "arrive", "far")):
        picked.append("get_rider_location")
    return picked


def answer(order_id: str, question: str) -> dict:
    chosen = _llm_pick(question)
    mode = "llm" if chosen else "rules"
    chosen = chosen or _rule_pick(question)
    # Status is always fetched: every answer must rest on it.
    names = list(dict.fromkeys(["get_order_status", *chosen]))
    results = {n: TOOLS[n](order_id) for n in names}

    status = results["get_order_status"]["status"]
    parts = [f"Your order {STATUS_TEXT[status]}."]
    reason = eta = None
    if "classify_delay" in results:
        reason = results["classify_delay"]["reason"]
        if reason:
            parts.append(f"It is delayed because {TEXT[reason]}.")
        elif status not in ("DELIVERED", "CANCELLED"):
            parts.append("Our records do not show a delay at the moment.")
    if "get_rider_location" in results:
        where = results["get_rider_location"]
        eta = where["eta_minutes"]
        if where["rider"]:
            parts.append(f"The rider was last seen at {where['rider']['lat']:.5f}, "
                         f"{where['rider']['lng']:.5f}.")
        elif results["get_order_status"]["rider_assigned"] and eta is not None:
            parts.append("The rider's live location is not available right now.")
        if eta is not None:
            parts.append(f"Estimated arrival is in about {eta} minutes.")
    return {"answer": " ".join(parts), "order_id": order_id, "status": status,
            "eta_minutes": eta, "delay_reason": reason, "tool_calls": names, "mode": mode}
