"""Offers and assignment.

Lock order is always: order row, then rider row, then offers. A rider's load is only
increased while that rider's row is locked, so capacity cannot be exceeded.
"""
import logging
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .. import config
from ..db import SessionLocal
from ..errors import APIError
from ..models import Offer, Order, User, utcnow
from . import events, locations
from .orders import lock_order

log = logging.getLogger("tomato")


def rider_load(db: Session, rider_id: str) -> int:
    """Orders being carried plus unexpired offers (an offer reserves a slot)."""
    carrying = db.scalar(select(func.count()).select_from(Order).where(
        Order.rider_id == rider_id, Order.status.in_(["READY", "PICKED_UP"])))
    reserved = db.scalar(select(func.count()).select_from(Offer).where(
        Offer.rider_id == rider_id, Offer.status == "OFFERED", Offer.expires_at > utcnow()))
    return carrying + reserved


def full_riders(db: Session, rider_ids: list[str]) -> set[str]:
    """Cheap bulk pre-filter (2 queries, no locks). The locked check below is authoritative."""
    loads: dict[str, int] = {}
    for model, condition in (
            (Order, Order.status.in_(["READY", "PICKED_UP"])),
            (Offer, (Offer.status == "OFFERED") & (Offer.expires_at > utcnow()))):
        for rider_id, n in db.execute(select(model.rider_id, func.count()).where(
                model.rider_id.in_(rider_ids), condition).group_by(model.rider_id)):
            loads[rider_id] = loads.get(rider_id, 0) + n
    capacity = db.execute(select(User.id, User.capacity).where(User.id.in_(list(loads))))
    return {rider_id for rider_id, cap in capacity if loads[rider_id] >= cap}


def dispatch_order(order_id: str) -> str | None:
    """Offer a READY order to the nearest online rider with a free slot. Returns offer id."""
    with SessionLocal() as db:
        order = db.scalar(select(Order).where(Order.id == order_id).with_for_update())
        if not order or order.status != "READY" or order.rider_id:
            return None
        now = utcnow()
        db.execute(update(Offer).where(Offer.order_id == order_id, Offer.status == "OFFERED",
                                       Offer.expires_at <= now).values(status="EXPIRED"))
        if db.scalar(select(Offer.id).where(Offer.order_id == order_id,
                                            Offer.status.in_(["OFFERED", "ACCEPTED"]))):
            db.commit()
            return None
        # Riders who were offered this order recently are skipped, so it moves on.
        tried = set(db.scalars(select(Offer.rider_id).where(
            Offer.order_id == order_id,
            Offer.created_at > now - timedelta(seconds=config.REOFFER_AFTER_SECONDS))))
        restaurant = db.get(User, order.restaurant_id)
        nearby = locations.nearest_online(restaurant.lat, restaurant.lng)
        busy = full_riders(db, nearby)
        for rider_id in nearby:
            if rider_id in tried or rider_id in busy:
                continue
            # SKIP LOCKED: a rider being updated elsewhere is passed over, never waited on.
            rider = db.scalar(select(User).where(User.id == rider_id, User.role == "rider")
                              .with_for_update(skip_locked=True))
            if not rider or rider_load(db, rider_id) >= rider.capacity:
                continue
            now = utcnow()
            offer = Offer(order_id=order_id, rider_id=rider_id, created_at=now,
                          expires_at=now + timedelta(seconds=config.OFFER_TTL_SECONDS))
            db.add(offer)
            db.commit()
            events.order_changed(order_id)
            return offer.id
        db.commit()
        return None


def accept_offer(db: Session, rider_id: str, offer_id: str) -> Order:
    order_id = db.scalar(select(Offer.order_id).where(Offer.id == offer_id,
                                                      Offer.rider_id == rider_id))
    if not order_id:
        raise APIError(404, "OFFER_NOT_FOUND", "Offer not found for this rider")
    order = lock_order(db, order_id)
    rider = db.scalar(select(User).where(User.id == rider_id).with_for_update())
    offer = db.scalar(select(Offer).where(Offer.id == offer_id).with_for_update())
    if offer.status == "ACCEPTED" and order.rider_id == rider_id:
        return order  # repeated accept from the winner is harmless
    if offer.status == "EXPIRED" or (offer.status == "OFFERED" and offer.expires_at <= utcnow()):
        offer.status = "EXPIRED"
        db.commit()
        events.order_changed(order_id, dispatch=True)
        raise APIError(409, "OFFER_EXPIRED", "Offer expired; the order moves to another rider")
    if offer.status != "OFFERED" or order.status != "READY" or order.rider_id:
        raise APIError(409, "OFFER_UNAVAILABLE", "Offer is no longer available")
    offer.status = "ACCEPTED"
    db.flush()
    # The offer no longer counts as reserved, so this checks the other commitments.
    if rider_load(db, rider_id) >= rider.capacity:
        db.rollback()
        raise APIError(409, "CAPACITY_EXCEEDED", "Rider is at capacity")
    order.rider_id = rider_id
    order.assigned_at = utcnow()
    db.commit()
    events.order_changed(order_id)
    return order


def live_offers(db: Session, rider_id: str) -> list[dict]:
    rows = db.scalars(select(Offer).where(Offer.rider_id == rider_id, Offer.status == "OFFERED",
                                          Offer.expires_at > utcnow()).order_by(Offer.created_at))
    return [{"offer_id": o.id, "order_id": o.order_id} for o in rows]


def sweep() -> None:
    """Expire old offers, then retry every READY order that has no live offer.
    This also recovers jobs lost if Redis restarts."""
    locations.prune()
    with SessionLocal() as db:
        db.execute(update(Offer).where(Offer.status == "OFFERED", Offer.expires_at <= utcnow())
                   .values(status="EXPIRED"))
        db.commit()
        live = select(Offer.order_id).where(Offer.status.in_(["OFFERED", "ACCEPTED"]))
        waiting = list(db.scalars(select(Order.id).where(
            Order.status == "READY", Order.rider_id.is_(None), Order.id.not_in(live))
            .order_by(Order.ready_at).limit(500)))
    for order_id in waiting:
        try:
            dispatch_order(order_id)
        except Exception:
            log.exception("dispatch failed for %s", order_id)
