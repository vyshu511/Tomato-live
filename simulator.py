"""G2: 200 orders, 100 moving riders, full lifecycle over the public API, then invariant checks.

  PAYMENT_WEBHOOK_SECRET=... python simulator.py --base http://localhost:8000
The target needs ENABLE_EVAL_ACTORS=true and a running worker."""
import argparse
import asyncio
import hashlib
import hmac
import json
import os
import random
import sys
import time
import uuid
from collections import Counter

import httpx

p = argparse.ArgumentParser()
p.add_argument("--base", default="http://localhost:8000")
p.add_argument("--orders", type=int, default=200)
p.add_argument("--riders", type=int, default=100)
p.add_argument("--duration", type=float, default=120, help="seconds over which orders arrive")
p.add_argument("--trip", type=float, default=8, help="seconds per delivery leg")
p.add_argument("--timeout", type=float, default=420)
p.add_argument("--lat", type=float, default=17.385)
p.add_argument("--lng", type=float, default=78.4867)
args = p.parse_args()
SECRET = os.environ["PAYMENT_WEBHOOK_SECRET"]

accepted = Counter()     # order id -> number of successful accepts
load = Counter()         # rider id -> orders currently held
peak = Counter()
delivered: set[str] = set()
errors = Counter()
waits: dict[str, float] = {}
ready_at: dict[str, float] = {}


def auth(actor, **extra):
    return {"Authorization": f"Bearer {actor['token']}", **extra}


async def call(c, method, path, **kw):
    for attempt in range(3):
        try:
            res = await c.request(method, path, **kw)
        except httpx.HTTPError as e:
            errors[type(e).__name__] += 1
        else:
            if res.status_code < 500:
                return res
            errors[res.status_code] += 1
        await asyncio.sleep(1 + attempt)
    raise RuntimeError(f"{method} {path} kept failing")


async def expect(c, method, path, **kw):
    res = await call(c, method, path, **kw)
    if res.status_code >= 300:
        errors[f"{res.status_code} {res.json()['error']['code']}"] += 1
        raise RuntimeError(res.text)
    return res.json()


async def deliver(c, rider, order_id):
    await asyncio.sleep(args.trip)
    for status in ("PICKED_UP", "DELIVERED"):
        await expect(c, "POST", f"/api/orders/{order_id}/status", headers=auth(rider),
                     json={"status": status})
        if status == "PICKED_UP":
            await asyncio.sleep(args.trip)
    load[rider["id"]] -= 1
    delivered.add(order_id)


async def rider_loop(c, rider, tasks, done):
    lat = args.lat + random.uniform(-0.008, 0.008)
    lng = args.lng + random.uniform(-0.008, 0.008)
    last_ping = 0.0
    base = f"/api/riders/{rider['id']}"
    await asyncio.sleep(random.random())
    while not done.is_set():
        if time.monotonic() - last_ping >= 5:
            lat += random.uniform(-0.0005, 0.0005)
            lng += random.uniform(-0.0005, 0.0005)
            await expect(c, "POST", f"{base}/location", headers=auth(rider),
                         json={"lat": lat, "lng": lng})
            last_ping = time.monotonic()
        for offer in (await expect(c, "GET", f"{base}/offers", headers=auth(rider)))["offers"]:
            res = await call(c, "POST", f"{base}/offers/{offer['offer_id']}/accept",
                             headers=auth(rider))
            if res.status_code == 200:
                oid = offer["order_id"]
                accepted[oid] += 1
                load[rider["id"]] += 1
                peak[rider["id"]] = max(peak[rider["id"]], load[rider["id"]])
                waits[oid] = time.monotonic() - ready_at.get(oid, time.monotonic())
                tasks.append(asyncio.create_task(deliver(c, rider, oid)))
            else:
                errors[res.json()["error"]["code"]] += 1
        await asyncio.sleep(1)


async def place_order(c, shop, customer, delay):
    await asyncio.sleep(delay)
    order = await expect(c, "POST", "/api/orders",
                         headers=auth(customer, **{"Idempotency-Key": str(uuid.uuid4())}),
                         json={"restaurant_id": shop["id"], "total": 250,
                               "dropoff": {"lat": args.lat + random.uniform(-0.02, 0.02),
                                           "lng": args.lng + random.uniform(-0.02, 0.02)}})
    body = json.dumps({"id": str(uuid.uuid4()), "type": "payment.succeeded",
                       "data": {"order_id": order["id"], "amount": 250}}).encode()
    t = int(time.time())
    sig = hmac.new(SECRET.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    await expect(c, "POST", "/api/payments/webhook", content=body,
                 headers={"X-Signature": f"t={t},v1={sig}", "Content-Type": "application/json"})
    for status in ("ACCEPTED", "READY"):
        if status == "READY":
            ready_at[order["id"]] = time.monotonic()
        await expect(c, "POST", f"/api/orders/{order['id']}/status", headers=auth(shop),
                     json={"status": status})


async def main():
    limits = httpx.Limits(max_connections=100)
    async with httpx.AsyncClient(base_url=args.base, timeout=60, limits=limits) as c:
        actors = await expect(c, "POST", "/api/eval/actors", json={
            "riders": args.riders, "restaurants": 10, "customers": 50,
            "near": {"lat": args.lat, "lng": args.lng}, "rider_capacity": 2})
        start, done, tasks = time.monotonic(), asyncio.Event(), []
        riders = [asyncio.create_task(rider_loop(c, x, tasks, done)) for x in actors["riders"]]
        results = await asyncio.gather(*(place_order(
            c, random.choice(actors["restaurants"]), random.choice(actors["customers"]),
            i * args.duration / args.orders) for i in range(args.orders)), return_exceptions=True)
        while len(delivered) < args.orders and time.monotonic() - start < args.timeout:
            await asyncio.sleep(1)
        done.set()
        results += await asyncio.gather(*riders, *tasks, return_exceptions=True)

    ordered = sorted(waits.values()) or [0]
    summary = {
        "orders": args.orders, "delivered": len(delivered),
        "double_assigned": sum(n > 1 for n in accepted.values()),
        "max_rider_load": max(peak.values(), default=0),
        "ready_to_assigned_p50_s": round(ordered[len(ordered) // 2], 2),
        "ready_to_assigned_p95_s": round(ordered[int(len(ordered) * 0.95)], 2),
        "seconds": round(time.monotonic() - start),
        "failed_tasks": sum(isinstance(x, BaseException) for x in results),
        "errors": dict(errors),
    }
    print(json.dumps(summary, indent=2))
    ok = (len(delivered) == args.orders and not summary["double_assigned"]
          and summary["max_rider_load"] <= 2 and not summary["failed_tasks"])
    sys.exit(0 if ok else 1)


asyncio.run(main())
