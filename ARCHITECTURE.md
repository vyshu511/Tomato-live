# Architecture

```mermaid
flowchart LR
  C[Customer, restaurant, rider] -->|REST| API[FastAPI]
  API -->|SSE| C
  P[Payment provider] -->|signed webhook| API
  API --> DB[(PostgreSQL)]
  API -->|GEO, heartbeats, queue, pub/sub| R[(Redis)]
  R -->|queue, GEO| W[Dispatch worker]
  W --> DB
  W -->|change notices| R
```

## Modules
| File | Purpose |
| --- | --- |
| app/main.py | Startup, routers, seeded logins, health |
| app/config.py, db.py, models.py | Settings, sessions, tables |
| app/schemas.py, errors.py, security.py | Validation, error format, JWT and passwords |
| app/redis_client.py | Redis connections and keys |
| app/routers/* | HTTP layer, one file per area |
| app/services/orders.py | Idempotent creation and state machine |
| app/services/dispatch.py | Offers, expiry, assignment |
| app/services/locations.py | Pings, nearest rider, offline pruning |
| app/services/tracking.py, eta.py | Visibility rules, snapshot, ETA |
| app/services/events.py, ratelimit.py | Post-commit notices, request limits |
| app/services/support.py | Support tools and delay classification |
| worker.py, simulator.py | Dispatch loop, load test |

## Data model
- **users**: all roles; restaurants have lat/lng, riders have capacity.
- **orders**: status, parties, total, payment flags, timestamps; unique (customer, idempotency key).
- **offers**: order, rider, status, expiry; partial unique index allows one OFFERED or ACCEPTED per order.
- **payment_events**: provider event id as primary key.
- **Redis**: `riders:geo`, `riders:seen`, `dispatch:queue`, pub/sub `order:{id}` and `rider:{id}`.

## Walkthrough questions

**How is double assignment prevented?** Dispatch and accept both take `SELECT ... FOR UPDATE` on the
order first, so work on one order is serialised. The rider row is locked before their load is
counted, so two orders cannot both take the last slot. A live offer reserves a slot. The partial
unique index is a database backstop. Lock order is order → rider → offer; dispatch uses
`SKIP LOCKED` and never waits on a rider, which avoids deadlock.

**What if a rider accepts after the timeout?** Accept compares `expires_at` with the current time
under the lock, so it returns 409 `OFFER_EXPIRED` even if the sweeper has not run yet. The order
is queued again and that rider is skipped for 120 s.

**How do location writes scale?** A ping is one Redis pipeline (GEOADD, ZADD, PUBLISH) and no
database query, because identity comes from the JWT. 1,000 riders at one ping per 5 s is about
200 pings/s. Beyond one Redis node, the GEO key would be split by city or zone.

**What if a queue message is lost?** The queue only speeds things up. Every second the worker also
scans PostgreSQL for READY orders with no live offer.

## Trade-offs
- A Redis list plus a database sweep instead of an outbox: simpler, up to about 1 s slower on loss.
- SKIP LOCKED can pass over the nearest rider for the instant their row is busy.
- One worker thread. Several workers are safe because of the locks, but each would sweep.
- With one rider nearby, a missed offer is retried only after 120 s.
- ETA: straight line × 1.3 at 20 km/h, 15 min preparation.
- Each SSE stream holds one Redis connection and reloads from the database every 15 s.
- The model only picks tools. Replies are templates filled from tool results, which limits wording
  but rules out invented statuses.
