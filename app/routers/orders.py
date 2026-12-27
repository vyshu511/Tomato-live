"""Order creation, status changes and reads."""
from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas import OrderCreate, StatusChange
from ..security import Actor, current_actor, require
from ..services import orders, tracking

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("", status_code=201)
def create(body: OrderCreate, response: Response,
           idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=200),
           actor: Actor = Depends(require("customer")), db: Session = Depends(get_db)):
    order, created = orders.create_order(db, actor.id, idempotency_key, body)
    if not created:
        response.status_code = 200
    return orders.order_json(order)


@router.post("/{order_id}/status")
def set_status(order_id: str, body: StatusChange, actor: Actor = Depends(current_actor),
               db: Session = Depends(get_db)):
    return orders.order_json(orders.change_status(db, order_id, actor, body.status))


@router.get("/{order_id}")
def get_order(order_id: str, actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    return orders.order_json(tracking.viewable_order(db, order_id, actor))
