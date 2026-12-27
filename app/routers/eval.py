"""Test hook for the evaluator. Answers 404 unless ENABLE_EVAL_ACTORS is on."""
import random

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import config
from ..db import get_db
from ..errors import APIError
from ..models import User, new_id
from ..schemas import EvalActors
from ..security import make_token
from ..services import locations

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


@router.post("/actors")
def create_actors(body: EvalActors, db: Session = Depends(get_db)):
    if not config.EVAL_ENABLED:
        raise APIError(404, "NOT_FOUND", "Not found")

    def near() -> tuple[float, float]:  # within roughly 1 km
        lat = body.near.lat + random.uniform(-0.008, 0.008)
        lng = body.near.lng + random.uniform(-0.008, 0.008)
        return max(-85.05, min(85.05, lat)), max(-180, min(180, lng))

    riders = [User(id=new_id(), role="rider", capacity=body.rider_capacity)
              for _ in range(body.riders)]
    shops = []
    for _ in range(body.restaurants):
        lat, lng = near()
        shops.append(User(id=new_id(), role="restaurant", lat=lat, lng=lng))
    customers = [User(id=new_id(), role="customer") for _ in range(body.customers)]
    db.add_all(riders + shops + customers)
    db.commit()
    # New riders start online near the point; they go offline after 60 s without pings.
    for rider in riders:
        locations.record_ping(rider.id, *near())

    def out(u: User) -> dict:
        return {"id": u.id, "token": make_token(u.id, u.role)}

    return {"riders": [{**out(u), "capacity": u.capacity} for u in riders],
            "restaurants": [out(u) for u in shops],
            "customers": [out(u) for u in customers]}
