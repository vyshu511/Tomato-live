"""The tracking snapshot shared by the SSE stream and the support tools."""
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..errors import APIError
from ..models import Offer, Order, User, utcnow
from ..security import Actor
from . import eta, locations


def can_view(db: Session, order: Order, actor: Actor) -> bool:
    if actor.role == "admin" or actor.id in (order.customer_id, order.restaurant_id, order.rider_id):
        return True
    if actor.role != "rider":
        return False
    return db.query(Offer.id).filter(Offer.order_id == order.id, Offer.rider_id == actor.id,
                                     Offer.status == "OFFERED",
                                     Offer.expires_at > utcnow()).first() is not None


def viewable_order(db: Session, order_id: str, actor: Actor) -> Order:
    order = db.get(Order, order_id)
    # Same answer for "missing" and "not yours", so ids cannot be probed.
    if not order or not can_view(db, order, actor):
        raise APIError(404, "ORDER_NOT_FOUND", "Order not found")
    return order


def snapshot(order_id: str) -> dict:
    with SessionLocal() as db:
        o = db.get(Order, order_id)
        shop = db.get(User, o.restaurant_id)
        base = {
            "order_id": o.id, "status": o.status, "rider_id": o.rider_id,
            "accepted_at": o.accepted_at,
            "restaurant": {"lat": shop.lat, "lng": shop.lng},
            "dropoff": {"lat": o.dropoff_lat, "lng": o.dropoff_lng},
        }
    rider = None
    if base["rider_id"] and base["status"] not in ("DELIVERED", "CANCELLED"):
        rider = locations.position(base["rider_id"])
    return with_rider(base, rider)


def with_rider(base: dict, rider: dict | None) -> dict:
    """Recompute ETA for a new rider position without touching the database."""
    return {**base, "rider": rider,
            "eta_minutes": eta.eta_minutes(base["status"], base["accepted_at"],
                                           base["restaurant"], base["dropoff"], rider)}


def public(snap: dict) -> dict:
    keys = ("order_id", "status", "rider_id", "rider", "eta_minutes")
    return {k: snap[k] for k in keys}
