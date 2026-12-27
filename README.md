# Tomato Live

Tomato Live is an order dispatch and live tracking backend built using FastAPI, PostgreSQL, Redis GEO, asynchronous dispatch workers, and Server-Sent Events (SSE).

**Live Backend:** https://tomato-live-drah.onrender.com  
**API Documentation:** https://tomato-live-drah.onrender.com/docs  
**Health Check:** https://tomato-live-drah.onrender.com/health  
**GitHub Repository:** https://github.com/vyshu511/Tomato-live  
**Architecture:** [ARCHITECTURE.md](ARCHITECTURE.md)

## Features

- JWT authentication with customer, restaurant, rider, and admin roles.
- Order creation with idempotency support.
- Order status validation and state transitions.
- Redis GEO-based rider location tracking.
- Nearest available rider dispatch.
- Rider offer expiry and capacity handling.
- Live order tracking using SSE.
- Payment webhook signature verification and duplicate event handling.
- AI support endpoint using order information.
- Operations delay reporting.

## Setup

Requirements: Python 3.12, PostgreSQL 14+, and Redis 6.2+.

```bash
pip install -r requirements.txt
cp .env.example .env
# Configure the environment variables
set -a; . ./.env; set +a
uvicorn app.main:app --port 8000
```

With `RUN_WORKER=true`, the dispatch worker runs inside the API process. To run it separately, set it to `false` and execute:

```bash
python worker.py
```

## Test Logins

Set `DEMO_PASSWORD` in the deployment environment to create these demo accounts:

- customer@demo.test
- restaurant@demo.test
- rider@demo.test

All three use the configured demo password.

The admin account is configured using `ADMIN_EMAIL` and `ADMIN_PASSWORD`.

Login endpoint: `POST /api/auth/login`

## API Endpoints

| Method and path | Purpose |
|---|---|
| POST `/api/auth/register` | Register an account |
| POST `/api/auth/login` | Login |
| POST `/api/eval/actors` | Create evaluation actors (when enabled) |
| POST `/api/orders` | Create an order (requires Idempotency-Key) |
| POST `/api/orders/{id}/status` | Update order status |
| GET `/api/orders/{id}` | Get order details |
| GET `/api/orders/{id}/track` | Track an order using SSE |
| POST `/api/riders/{id}/location` | Update rider location |
| GET `/api/riders/{id}/offers` | Get rider offers |
| POST `/api/riders/{id}/offers/{offerId}/accept` | Accept a rider offer |
| POST `/api/payments/webhook` | Process signed payment webhooks |
| POST `/api/support/ask` | Ask order-related support questions |
| GET `/api/ops/delays` | View operational delay reports |

Errors use a consistent structure:

```json
{
  "error": {
    "code": "ERROR_CODE",
    "message": "Error description",
    "details": {}
  }
}
```

## Order Status Rules

The order state flow is:

`PLACED → ACCEPTED → READY → PICKED_UP → DELIVERED`

- Payment must succeed before an order is accepted.
- The restaurant updates ACCEPTED and READY.
- The assigned rider updates PICKED_UP and DELIVERED.
- Cancellation is restricted according to the order state and user role.
- Cancelled paid orders are flagged as `refund_required`; an actual refund is not initiated.

## Payment Webhook

The payment webhook verifies the `X-Signature` header using HMAC-SHA256.

- Duplicate event IDs are handled idempotently.
- Repeated events with the same body do not change the order again.
- Reusing an event ID with a different body returns a conflict.
- Timestamps outside the allowed 300-second window are rejected.

## Live Tracking

The endpoint `GET /api/orders/{id}/track` provides Server-Sent Events (SSE).

It sends order status, rider ID, rider location, and estimated delivery time. The stream closes after delivery or cancellation.

ETA is currently a straight-line estimate and does not use road or traffic data.

## Tests and Simulator

Tests use separate database and Redis configurations. They can flush the Redis database, so use disposable test instances.

```bash
createdb tomato_test
TEST_DATABASE_URL=postgresql://... TEST_REDIS_URL=redis://localhost:6379/15 pytest -q
```

Run the dispatch simulator:

```bash
PAYMENT_WEBHOOK_SECRET=... python simulator.py --base http://localhost:8000 --orders 200 --riders 100
```

## Deployment on Render

The backend is deployed on Render.

- Backend service: https://tomato-live-drah.onrender.com
- Health endpoint: `/health`
- API documentation: `/docs`

The application uses PostgreSQL for persistent data and Redis for location and dispatch operations.

The dispatch worker runs inside the API process when `RUN_WORKER=true`. Run a single web process with this configuration to avoid starting multiple workers.

Free hosting services may sleep when idle, which can interrupt background processing until the service wakes up.

## Feature Status

| Feature | Status |
|---|---|
| M1 Authentication, roles, validation, errors | Tested locally |
| M2 State machine and idempotency | Tested locally |
| M3 Redis GEO and rider offline detection | Tested locally |
| M4 Dispatch, offer expiry, capacity handling | Tested locally |
| M5 SSE tracking and ETA | Implemented; live full-flow verification pending |
| M6 Signed payment webhook | Tested locally |
| M7 Support and delay classification | Rule-based path tested; model tool selection tested with mocked reply |
| G1 Dispatch race tests | Implemented |
| G2 Order simulator | Implemented |
| Bonus rate limiting | Login, register, and support |
| Bonus batching and surge | Not implemented |
| Render deployment | Deployed; health check verified |

**Live verification completed:** `/health` returns `{"status":"ok"}` and `/docs` is accessible.

**Pending verification:** Complete live order-to-delivery flow, including payment, rider assignment, acceptance, tracking, and delivery.

## Known Limitations

- Database tables are created at application startup; migrations are not yet implemented.
- Rider accounts cannot be deactivated before their seven-day token expires.
- ETA does not use road-network or traffic information.
- Cancelled paid orders are flagged for refunds, but refunds are not actually processed.

## AI Usage Log

| Date | Tool | Usage |
|---|---|---|
| 27 Dec 2026 | Claude (Anthropic) | Backend design, code, tests, simulator, and documentation |
| 27 Dec 2026 | ChatGPT | Frontend assistance, deployment troubleshooting, CORS guidance, and README improvements |

AI tools assisted development. The project owner is responsible for understanding, testing, and explaining the implementation.
