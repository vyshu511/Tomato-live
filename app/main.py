
"""Application entry point: routers, error format, startup, health check."""

import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select, text

import worker

from . import config, errors
from .db import SessionLocal, engine, init_db
from .models import User
from .redis_client import r
from .routers import auth, eval, orders, payments, riders, support, tracking
from .security import hash_password


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s"
)

logging.getLogger("httpx").setLevel(logging.WARNING)


def seed_logins() -> None:
    """Create the admin and, if DEMO_PASSWORD is set, one demo login per role."""

    wanted = []

    if config.ADMIN_EMAIL and config.ADMIN_PASSWORD:
        wanted.append(
            (config.ADMIN_EMAIL.lower(), config.ADMIN_PASSWORD, "admin")
        )

    if config.DEMO_PASSWORD:
        wanted += [
            (f"{role}@demo.test", config.DEMO_PASSWORD, role)
            for role in ("customer", "restaurant", "rider")
        ]

    with SessionLocal() as db:
        for email, password, role in wanted:
            if not db.scalar(select(User.id).where(User.email == email)):
                db.add(
                    User(
                        email=email,
                        password_hash=hash_password(password),
                        role=role,
                        capacity=2 if role == "rider" else None,
                        lat=17.385 if role == "restaurant" else None,
                        lng=78.4867 if role == "restaurant" else None,
                    )
                )

        db.commit()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    seed_logins()

    stop = threading.Event()
    thread = None

    if config.RUN_WORKER:
        thread = threading.Thread(
            target=worker.run,
            args=(stop,),
            daemon=True
        )
        thread.start()

    yield

    stop.set()

    if thread:
        thread.join(timeout=5)


app = FastAPI(
    title="Tomato Live",
    version="1.0.0",
    lifespan=lifespan,
    description="Order dispatch and live tracking backend."
)


# CORS configuration: allow the deployed Tomato Live frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://tomato-live-frontend-y8e1.onrender.com"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Install consistent error handlers
errors.install(app)


# Register API routers
for module in (
    auth,
    orders,
    riders,
    tracking,
    payments,
    support,
    eval
):
    app.include_router(module.router)


@app.get("/", tags=["system"])
def root():
    return {
        "service": "tomato-live",
        "docs": "/docs"
    }


@app.get("/health", tags=["system"])
def health():
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))

    r.ping()

    return {
        "status": "ok"
    }
