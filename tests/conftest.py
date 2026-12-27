"""Real PostgreSQL + Redis + a live uvicorn server. Point TEST_DATABASE_URL / TEST_REDIS_URL at
throwaway instances: the Redis database is flushed."""
import hashlib
import hmac
import json
import os
import socket
import threading
import time
import uuid

os.environ.update(
    DATABASE_URL=os.getenv("TEST_DATABASE_URL", "postgresql://tomato:tomato@localhost/tomato_test"),
    REDIS_URL=os.getenv("TEST_REDIS_URL", "redis://localhost:6379/15"),
    JWT_SECRET="test-only-jwt-secret-0123456789abcdef", PAYMENT_WEBHOOK_SECRET="test-webhook-secret",
    ENABLE_EVAL_ACTORS="true", RUN_WORKER="true", ADMIN_EMAIL="admin@test.local",
    ADMIN_PASSWORD="test-admin-password", ANTHROPIC_API_KEY="", RATE_LIMIT_PER_MINUTE="10000")

import httpx
import pytest
import uvicorn

from app.main import app
from app.redis_client import r


@pytest.fixture(scope="session")
def base_url():
    r.flushdb()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


class World:
    """One isolated neighbourhood of actors, plus helpers for common steps."""

    def __init__(self, client, riders, lat, customers=1):
        self.c, self.lat, self.lng = client, lat, 10.0
        data = client.post("/api/eval/actors", json={
            "riders": riders, "restaurants": 1, "customers": customers,
            "near": {"lat": lat, "lng": self.lng}, "rider_capacity": 2}).json()
        self.riders, self.shop = data["riders"], data["restaurants"][0]
        self.customer = data["customers"][0]
        self.customers = data["customers"]

    @staticmethod
    def auth(actor, **extra):
        return {"Authorization": f"Bearer {actor['token']}", **extra}

    def order(self, total=500, key=None, customer=None):
        headers = self.auth(customer or self.customer, **{"Idempotency-Key": key or str(uuid.uuid4())})
        res = self.c.post("/api/orders", headers=headers,
                          json={"restaurant_id": self.shop["id"], "total": total})
        assert res.status_code == 201, res.text
        return res.json()

    def webhook(self, order_id, amount=500, event=None, stamp=None, secret="test-webhook-secret"):
        body = json.dumps({"id": event or str(uuid.uuid4()), "type": "payment.succeeded",
                           "data": {"order_id": order_id, "amount": amount}}).encode()
        t = stamp or int(time.time())
        sig = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
        return self.c.post("/api/payments/webhook", content=body,
                           headers={"X-Signature": f"t={t},v1={sig}"})

    def status(self, actor, order_id, value):
        return self.c.post(f"/api/orders/{order_id}/status", headers=self.auth(actor),
                           json={"status": value})

    def ready(self, total=500):
        order = self.order(total)
        assert self.webhook(order["id"], total).status_code == 200
        assert self.status(self.shop, order["id"], "ACCEPTED").status_code == 200
        assert self.status(self.shop, order["id"], "READY").status_code == 200
        return order["id"]

    def ping(self, rider, dlat=0.0, dlng=0.0):
        res = self.c.post(f"/api/riders/{rider['id']}/location", headers=self.auth(rider),
                          json={"lat": self.lat + dlat, "lng": self.lng + dlng})
        assert res.status_code == 200, res.text

    def offers(self, rider):
        return self.c.get(f"/api/riders/{rider['id']}/offers", headers=self.auth(rider)).json()["offers"]

    def accept(self, rider, offer_id):
        return self.c.post(f"/api/riders/{rider['id']}/offers/{offer_id}/accept",
                           headers=self.auth(rider))

    def wait_offer(self, order_id, riders=None, timeout=8):
        end = time.time() + timeout
        while time.time() < end:
            for rider in riders or self.riders:
                for offer in self.offers(rider):
                    if offer["order_id"] == order_id:
                        return rider, offer["offer_id"]
            time.sleep(0.1)
        raise AssertionError("no offer arrived")


@pytest.fixture
def client(base_url):
    limits = httpx.Limits(max_connections=60)
    with httpx.Client(base_url=base_url, timeout=30, limits=limits) as c:
        yield c


_areas = iter(range(-60, 60))


@pytest.fixture
def world(client):
    # Each world sits 1 degree (about 111 km) apart, so tests cannot see each other's riders.
    return lambda riders=2, customers=1: World(client, riders, next(_areas), customers)
