"""Location pings, offers and acceptance. A rider may only act for themselves."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import APIError
from ..schemas import Point
from ..security import Actor, require
from ..services import dispatch, locations, orders

router = APIRouter(prefix="/api/riders", tags=["riders"])


def _own(rider_id: str, actor: Actor) -> None:
    if actor.role != "admin" and actor.id != rider_id:
        raise APIError(403, "FORBIDDEN", "Not your rider account")


@router.post("/{rider_id}/location")
def location(rider_id: str, body: Point, actor: Actor = Depends(require("rider"))):
    _own(rider_id, actor)  # identity comes from the JWT: no database query per ping
    at = locations.record_ping(rider_id, body.lat, body.lng)
    return {"rider_id": rider_id, "lat": body.lat, "lng": body.lng, "at": at}


@router.get("/{rider_id}/offers")
def offers(rider_id: str, actor: Actor = Depends(require("rider", "admin")),
           db: Session = Depends(get_db)):
    _own(rider_id, actor)
    return {"offers": dispatch.live_offers(db, rider_id)}


@router.post("/{rider_id}/offers/{offer_id}/accept")
def accept(rider_id: str, offer_id: str, actor: Actor = Depends(require("rider")),
           db: Session = Depends(get_db)):
    _own(rider_id, actor)
    order = dispatch.accept_offer(db, rider_id, offer_id)
    return {**orders.order_json(order), "offer_id": offer_id}
