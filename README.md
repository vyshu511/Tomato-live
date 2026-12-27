# Tomato Live

Order dispatch and live tracking backend: FastAPI, PostgreSQL, Redis GEO, a dispatch worker and SSE.
API docs: `/docs`. Design: [ARCHITECTURE.md](ARCHITECTURE.md).

## Setup
Needs Python 3.12, PostgreSQL 14+ and Redis 6.2+.

    pip install -r requirements.txt
    cp .env.example .env          # fill in the values
    set -a; . ./.env; set +a
    uvicorn app.main:app --port 8000

With `RUN_WORKER=true` the worker runs inside the API. To run it separately, set it to `false`
and run `python worker.py`.

## Test logins
Set `DEMO_PASSWORD` to create `customer@demo.test`, `restaurant@demo.test` and `rider@demo.test`.
The admin comes from `ADMIN_EMAIL` / `ADMIN_PASSWORD`. Log in at `POST /api/auth/login`.

## API
| Method and path | Role | Body |
| --- | --- | --- |
| POST /api/auth/register, /login | public | email, password (register also: role, location, capacity) |
| POST /api/eval/actors | public, only if flag on | riders, restaurants, customers, near, rider_capacity |
| POST /api/orders + `Idempotency-Key` | customer | restaurant_id, total (or items), dropoff (optional) |
| POST /api/orders/{id}/status | by role | status |
| GET /api/orders/{id}, /track (SSE) | parties to the order | |
| POST /api/riders/{id}/location | that rider | lat, lng |
| GET /api/riders/{id}/offers | that rider, admin | |
| POST /api/riders/{id}/offers/{offerId}/accept | that rider | |
| POST /api/payments/webhook | signed | see below |
| POST /api/support/ask | customer, admin | question, order_id (optional) |
| GET /api/ops/delays | admin | |

The problem statement does not define the order, location or support bodies; the shapes above are
our choice. Errors are always `{"error": {"code", "message", "details"}}`.

**Status rules.** PLACED → ACCEPTED (paid only) → READY → PICKED_UP → DELIVERED. The restaurant sets
ACCEPTED and READY; the assigned rider sets PICKED_UP and DELIVERED. The customer can cancel while
PLACED or ACCEPTED, the restaurant or admin until pickup. A cancelled paid order is flagged
`refund_required` (no refund is actually sent).

**Webhook.** `X-Signature: t=<unix>,v1=<hex HMAC-SHA256(secret, "<t>.<raw body>")>`. Timestamps
more than 300 s off are rejected. A repeated event id returns 200 with `"duplicate": true` and
changes nothing; the same id with a different body returns 409.

**SSE.** `GET /api/orders/{id}/track` with a Bearer header. Sends `update` events with status,
rider_id, rider position and eta_minutes; closes after DELIVERED or CANCELLED.

## Tests and simulator
Tests **flush the Redis database** they use. Point them at throwaway instances.

    createdb tomato_test
    TEST_DATABASE_URL=postgresql://... TEST_REDIS_URL=redis://localhost:6379/15 pytest -q
    PAYMENT_WEBHOOK_SECRET=... python simulator.py --base http://localhost:8000 --orders 200 --riders 100

## Deploy on Render
1. Create a PostgreSQL database (for example on Neon) and a Redis instance (Render Key Value or
   Redis Cloud), ideally in the same region as the web service. Use the `noeviction` policy.
2. In Render choose New → Blueprint, pick this repo and fill in the variables.
3. Check `/health`, `/docs`, then run the simulator against the live URL.

The dispatch worker runs inside the web process so one service is enough. A free web service that
sleeps when idle also stops the worker, so use a plan that stays awake or an uptime pinger.
The worker polls Redis every second, so avoid Redis plans with small command quotas.
Run a single web process: each process with RUN_WORKER=true starts its own worker.

## Feature status
| Item | Status |
| --- | --- |
| M1 auth, roles, validation, errors | Working, tested locally |
| M2 state machine, idempotency | Working, tested locally |
| M3 Redis GEO, 60 s offline | Working, tested locally |
| M4 dispatch, 30 s expiry, capacity | Working, tested locally |
| M5 SSE tracking and ETA | Working; ETA is a straight-line estimate, no road or traffic data |
| M6 signed webhook | Working, tested locally |
| M7 support and delay classes | Rule-based path tested. Model tool selection tested only with a mocked reply |
| G1 race tests, G2 simulator | Done |
| Bonus: rate limiting | Login, register and support only |
| Bonus: batching, surge | Not implemented (capacity 2 does not plan a shared route) |
| Render deployment | Configuration provided, not yet deployed or tested |

Known limits: tables are created at startup (no migrations); rider accounts cannot be deactivated
before their 7-day token expires.

## AI usage log
| Date | Tool | Used for |
| --- | --- | --- |
| 27 Dec 2026 | Claude (Anthropic) | Design, code, tests, simulator and docs from the official problem statement; tests run in Claude's sandbox |
