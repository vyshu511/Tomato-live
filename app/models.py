"""Tables. PostgreSQL is the source of truth; constraints back up the application checks."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer,
                        Numeric, String, UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def new_id() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ts(**kwargs):
    return mapped_column(DateTime(timezone=True), **kwargs)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    role: Mapped[str] = mapped_column(String(12))
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(200))
    lat: Mapped[float | None] = mapped_column(Float)  # restaurants only
    lng: Mapped[float | None] = mapped_column(Float)
    capacity: Mapped[int | None] = mapped_column(Integer)  # riders only
    created_at: Mapped[datetime] = ts(default=utcnow)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    customer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    rider_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(10), default="PLACED")
    total: Mapped[float] = mapped_column(Numeric(12, 2))
    dropoff_lat: Mapped[float] = mapped_column(Float)
    dropoff_lng: Mapped[float] = mapped_column(Float)
    paid: Mapped[bool] = mapped_column(Boolean, default=False)
    refund_required: Mapped[bool] = mapped_column(Boolean, default=False)
    idempotency_key: Mapped[str] = mapped_column(String(200))
    request_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = ts(default=utcnow)
    accepted_at: Mapped[datetime | None] = ts()
    ready_at: Mapped[datetime | None] = ts()
    assigned_at: Mapped[datetime | None] = ts()
    picked_up_at: Mapped[datetime | None] = ts()
    delivered_at: Mapped[datetime | None] = ts()
    __table_args__ = (
        UniqueConstraint("customer_id", "idempotency_key", name="uq_order_idempotency"),
        CheckConstraint("total > 0", name="ck_total_positive"),
        Index("ix_orders_status", "status"),
        Index("ix_orders_rider", "rider_id", "status"),
    )


class Offer(Base):
    __tablename__ = "offers"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    rider_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(10), default="OFFERED")  # ACCEPTED, EXPIRED, CANCELLED
    created_at: Mapped[datetime] = ts(default=utcnow)
    expires_at: Mapped[datetime] = ts()
    __table_args__ = (
        # The database itself refuses a second live or accepted offer for one order.
        Index("uq_one_active_offer", "order_id", unique=True,
              postgresql_where=text("status IN ('OFFERED','ACCEPTED')")),
        Index("ix_offers_rider", "rider_id", "status"),
    )


class PaymentEvent(Base):
    __tablename__ = "payment_events"
    id: Mapped[str] = mapped_column(String(200), primary_key=True)  # provider event id
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"))
    body_hash: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = ts(default=utcnow)
