"""Signed payment webhook: verify the raw bytes, then apply each event once."""
import hashlib
import hmac
import time

from fastapi import APIRouter, Depends, Header, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import config
from ..db import get_db
from ..errors import APIError
from ..models import PaymentEvent
from ..schemas import PaymentWebhook
from ..services import events
from ..services.orders import lock_order

router = APIRouter(prefix="/api/payments", tags=["payments"])


def verify_signature(raw: bytes, header: str) -> None:
    try:
        parts = dict(p.strip().split("=", 1) for p in header.split(","))
        stamp, given = parts["t"], parts["v1"]
        age = abs(time.time() - int(stamp))
    except (KeyError, ValueError):
        raise APIError(401, "INVALID_SIGNATURE", "Malformed X-Signature header")
    expected = hmac.new(config.PAYMENT_WEBHOOK_SECRET.encode(), f"{stamp}.".encode() + raw,
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), given.encode()):
        raise APIError(401, "INVALID_SIGNATURE", "Signature mismatch")
    if age > config.WEBHOOK_TOLERANCE_SECONDS:
        raise APIError(401, "STALE_SIGNATURE", "Timestamp outside the allowed window")


def apply_payment(db: Session, raw: bytes, event: PaymentWebhook) -> dict:
    digest = hashlib.sha256(raw).hexdigest()

    def duplicate(seen: PaymentEvent) -> dict:
        if seen.body_hash != digest:
            raise APIError(409, "EVENT_ID_REUSED", "Event id already used with another body")
        return {"received": True, "duplicate": True}

    if seen := db.get(PaymentEvent, event.id):
        return duplicate(seen)
    order = lock_order(db, event.data.order_id)
    if event.data.amount != order.total:
        raise APIError(422, "AMOUNT_MISMATCH", "Amount does not match the order total")
    db.add(PaymentEvent(id=event.id, order_id=order.id, body_hash=digest))
    try:
        db.flush()
    except IntegrityError:  # the same event is being processed in parallel
        db.rollback()
        return duplicate(db.get(PaymentEvent, event.id))
    order.paid = True
    if order.status == "CANCELLED":
        order.refund_required = True
    db.commit()
    events.order_changed(order.id)
    return {"received": True, "duplicate": False}


@router.post("/webhook")
async def webhook(request: Request, x_signature: str = Header(default=""),
                  db: Session = Depends(get_db)):
    raw = await request.body()
    verify_signature(raw, x_signature)  # before parsing anything
    try:
        event = PaymentWebhook.model_validate_json(raw)
    except ValidationError:
        raise APIError(422, "VALIDATION_ERROR", "Invalid webhook body")
    if event.type != "payment.succeeded":
        return {"received": True, "ignored": True}
    return await run_in_threadpool(apply_payment, db, raw, event)
