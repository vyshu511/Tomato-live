"""Nearest rider, expiry, offline detection and races (G1)."""
import random
import time
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select

from app import config
from app.db import SessionLocal
from app.models import Offer, Order
from app.redis_client import SEEN_KEY, r
from app.services import dispatch, locations


def test_nearest_rider_first(world):
    w = world(riders=3)
    for rider, offset in zip(w.riders, (0.03, 0.01, 0.02)):
        w.ping(rider, dlat=offset)
    rider, _ = w.wait_offer(w.ready())
    assert rider == w.riders[1]


def test_offline_rider_is_skipped_and_removed(world):
    w = world(riders=2)
    silent, live = w.riders
    w.ping(silent)
    w.ping(live, dlat=0.02)
    r.zadd(SEEN_KEY, {silent["id"]: time.time() - 61})
    rider, _ = w.wait_offer(w.ready())
    assert rider == live
    assert locations.position(silent["id"]) is None
    assert silent["id"] not in locations.nearest_online(w.lat, w.lng)


def test_expired_offer_moves_on_and_late_accept_fails(world, monkeypatch):
    monkeypatch.setattr(config, "OFFER_TTL_SECONDS", 1)
    w = world(riders=2)
    first, second = w.riders
    w.ping(first)
    w.ping(second, dlat=0.02)
    oid = w.ready()
    rider, offer = w.wait_offer(oid)
    assert rider == first
    time.sleep(1.2)
    late = w.accept(first, offer)
    assert late.status_code == 409 and late.json()["error"]["code"] == "OFFER_EXPIRED"
    monkeypatch.setattr(config, "OFFER_TTL_SECONDS", 30)
    end = time.time() + 8
    while not w.offers(second) and time.time() < end:
        time.sleep(0.1)
    # The second offer to `second` may have been made with the short TTL; wait for a live one.
    rider, offer = w.wait_offer(oid, [second])
    assert w.accept(second, offer).json()["rider_id"] == second["id"]
    assert w.accept(first, offer).status_code == 404


def _loads(order_ids):
    with SessionLocal() as db:
        offers = db.execute(select(Offer.order_id, Offer.rider_id).where(
            Offer.order_id.in_(order_ids), Offer.status.in_(["OFFERED", "ACCEPTED"]))).all()
        per_rider = db.execute(select(Order.rider_id, func.count()).where(
            Order.id.in_(order_ids), Order.rider_id.is_not(None)).group_by(Order.rider_id)).all()
    return offers, dict(per_rider)


def test_parallel_dispatch_respects_capacity_and_single_rider(world):
    w = world(riders=5)
    for rider in w.riders:
        w.ping(rider)
    with ThreadPoolExecutor(10) as pool:
        order_ids = list(pool.map(lambda _: w.ready(), range(30)))
    jobs = order_ids * 5
    random.shuffle(jobs)
    with ThreadPoolExecutor(20) as pool:
        list(pool.map(dispatch.dispatch_order, jobs))  # races the live worker too
    time.sleep(2)
    offers, _ = _loads(order_ids)
    assert len(offers) == 10  # 5 riders x capacity 2
    assert len({o for o, _ in offers}) == 10  # never two offers for one order

    pending = [(rider, o["offer_id"]) for rider in w.riders for o in w.offers(rider)] * 5
    random.shuffle(pending)
    with ThreadPoolExecutor(20) as pool:
        results = list(pool.map(lambda p: w.accept(*p), pending))
    assert all(x.status_code == 200 for x in results), [x.text for x in results if x.status_code != 200]
    time.sleep(1.5)
    offers, per_rider = _loads(order_ids)
    assert sorted(per_rider.values()) == [2, 2, 2, 2, 2]
    assert len(offers) == 10
