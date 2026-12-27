"""Order creation (idempotent) and the order state machine."""
import hashlib
import json

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..errors import APIError
from ..models import Offer, Order, User, utcnow
from ..security import Actor
from . import events

# current status -> allowed next statuses
TRANSITIONS = {
    "PLACED": {"ACCEPTED", "CANCELLED"},
    "ACCEPTED": {"READY", "CANCELLED"},
    "READY": {"PICKED_UP", "CANCELLED"},
    "PICKED_UP": {"DELIVERED"},
    "DELIVERED": set(),
    "CANCELLED": set(),
}


def order_json(o: Order) -> dict:
    return {
        "id": o.id, "status": o.status, "total": float(o.total),
        "customer_id": o.customer_id, "restaurant_id": o.restaurant_id, "rider_id": o.rider_id,
        "paid": o.paid, "refund_required": o.refund_required,
        "dropoff": {"lat": o.dropoff_lat, "lng": o.dropoff_lng},
        "created_at": o.created_at.isoformat(),
    }


def create_order(db: Session, customer_id: str, key: str, data) -> tuple[Order, bool]:
    """Returns (order, created). The same key with the same body returns the same order."""
    body = json.dumps(data.model_dump(), sort_keys=True)
    digest = hashlib.sha256(body.encode()).hexdigest()

    def existing() -> Order | None:
        return db.scalar(select(Order).where(Order.customer_id == customer_id,
                                             Order.idempotency_key == key))

    def replay(order: Order):
        if order.request_hash != digest:
            raise APIError(409, "IDEMPOTENCY_KEY_REUSED", "Key already used with a different body")
        return order, False

    if found := existing():
        return replay(found)
    restaurant = db.get(User, data.restaurant_id)
    if not restaurant or restaurant.role != "restaurant":
        raise APIError(404, "RESTAURANT_NOT_FOUND", "Unknown restaurant_id")
    drop_lat, drop_lng = ((data.dropoff.lat, data.dropoff.lng) if data.dropoff
                          else (restaurant.lat, restaurant.lng))
    order = Order(customer_id=customer_id, restaurant_id=restaurant.id, total=data.amount(),
                  dropoff_lat=drop_lat, dropoff_lng=drop_lng,
                  idempotency_key=key, request_hash=digest)
    db.add(order)
    try:
        db.commit()
    except IntegrityError:  # a parallel request with the same key won the race
        db.rollback()
        if found := existing():
            return replay(found)
        raise
    events.order_changed(order.id)
    return order, True


def lock_order(db: Session, order_id: str) -> Order:
    order = db.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if not order:
        raise APIError(404, "ORDER_NOT_FOUND", "Order not found")
    return order


def _authorise(order: Order, actor: Actor, target: str) -> None:
    if actor.role == "admin":
        return
    owner = {"restaurant": order.restaurant_id, "rider": order.rider_id,
             "customer": order.customer_id}.get(actor.role)
    if owner != actor.id:
        raise APIError(403, "FORBIDDEN", "You are not a party to this order")
    allowed = {"restaurant": {"ACCEPTED", "READY", "CANCELLED"},
               "rider": {"PICKED_UP", "DELIVERED"},
               "customer": {"CANCELLED"}}[actor.role]
    if target not in allowed:
        raise APIError(403, "FORBIDDEN", f"A {actor.role} cannot set {target}")


def change_status(db: Session, order_id: str, actor: Actor, target: str) -> Order:
    order = lock_order(db, order_id)
    _authorise(order, actor, target)
    if target not in TRANSITIONS[order.status]:
        raise APIError(409, "ILLEGAL_TRANSITION", f"Cannot move from {order.status} to {target}")
    if target == "ACCEPTED" and not order.paid:
        raise APIError(409, "PAYMENT_REQUIRED", "Order cannot be accepted before payment")
    if target == "CANCELLED" and actor.role == "customer" and order.status == "READY":
        raise APIError(409, "CANCELLATION_NOT_ALLOWED", "Food is already prepared")
    if target == "PICKED_UP" and not order.rider_id:
        raise APIError(409, "NO_RIDER_ASSIGNED", "No rider has accepted this order")

    order.status = target
    if target == "ACCEPTED":
        order.accepted_at = utcnow()
    elif target == "READY":
        order.ready_at = utcnow()
    elif target == "PICKED_UP":
        order.picked_up_at = utcnow()
    elif target == "DELIVERED":
        order.delivered_at = utcnow()
    elif target == "CANCELLED":
        order.refund_required = order.paid
        db.execute(update(Offer).where(Offer.order_id == order.id,
                                       Offer.status.in_(["OFFERED", "ACCEPTED"]))
                   .values(status="CANCELLED"))
    db.commit()
    events.order_changed(order.id, dispatch=target == "READY" and not order.rider_id)
    return order
