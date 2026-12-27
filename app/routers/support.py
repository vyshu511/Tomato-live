"""Customer support and the operations delay report."""
from collections import Counter

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import APIError
from ..models import Order
from ..schemas import Ask
from ..security import Actor, require
from ..services import support, tracking
from ..services.ratelimit import limit

router = APIRouter(prefix="/api", tags=["support"])


@router.post("/support/ask", dependencies=[Depends(limit("support"))])
def ask(body: Ask, actor: Actor = Depends(require("customer", "admin")),
        db: Session = Depends(get_db)):
    if body.order_id:
        order_id = tracking.viewable_order(db, body.order_id, actor).id
    else:  # the caller's most recent order
        order_id = db.scalar(select(Order.id).where(Order.customer_id == actor.id)
                             .order_by(Order.created_at.desc()).limit(1))
        if not order_id:
            raise APIError(404, "ORDER_NOT_FOUND", "You have no orders")
    db.close()  # do not hold a connection while a model call is in flight
    return support.answer(order_id, body.question)


@router.get("/ops/delays")
def delays(actor: Actor = Depends(require("admin")), db: Session = Depends(get_db)):
    ids = list(db.scalars(select(Order.id).where(Order.status.not_in(["DELIVERED", "CANCELLED"]))
                          .order_by(Order.created_at).limit(200)))
    db.close()
    delayed = [{"order_id": i, **d} for i in ids if (d := support.classify_delay(i))["delayed"]]
    return {"checked": len(ids), "by_reason": Counter(d["reason"] for d in delayed),
            "orders": delayed}
