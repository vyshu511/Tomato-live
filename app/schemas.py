"""Request validation."""
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Point(BaseModel):
    # Redis GEO only accepts latitudes within +/-85.05112878.
    lat: float = Field(ge=-85.05, le=85.05)
    lng: float = Field(ge=-180, le=180)


class Item(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    qty: int = Field(default=1, ge=1, le=100)
    price: Decimal = Field(gt=0, le=100000, decimal_places=2)


class OrderCreate(BaseModel):
    restaurant_id: str = Field(min_length=1, max_length=36)
    total: Decimal | None = Field(default=None, gt=0, le=1000000, decimal_places=2)
    items: list[Item] | None = Field(default=None, min_length=1, max_length=50)
    dropoff: Point | None = None  # defaults to the restaurant's location

    @model_validator(mode="after")
    def has_amount(self):
        if self.total is None and not self.items:
            raise ValueError("Provide total or items")
        if self.total is not None and self.items and self.total != self._sum():
            raise ValueError("total does not match items")
        return self

    def _sum(self) -> Decimal:
        return sum((i.price * i.qty for i in self.items), Decimal(0))

    def amount(self) -> Decimal:
        return self.total if self.total is not None else self._sum()

    def model_dump(self, **kwargs):
        kwargs.setdefault("mode", "json")
        return super().model_dump(**kwargs)


class StatusChange(BaseModel):
    status: Literal["PLACED", "ACCEPTED", "READY", "PICKED_UP", "DELIVERED", "CANCELLED"]


class Register(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=254)
    password: str = Field(min_length=8, max_length=128)
    role: Literal["customer", "restaurant", "rider"]
    location: Point | None = None  # required for restaurants
    capacity: int = Field(default=2, ge=1, le=10)


class Login(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


class EvalActors(BaseModel):
    model_config = ConfigDict(extra="forbid")
    riders: int = Field(ge=0, le=1000)
    restaurants: int = Field(ge=0, le=500)
    customers: int = Field(ge=0, le=1000)
    near: Point
    rider_capacity: int = Field(default=2, ge=1, le=10)


class PaymentData(BaseModel):
    order_id: str = Field(min_length=1, max_length=36)
    amount: Decimal = Field(gt=0)


class PaymentWebhook(BaseModel):
    id: str = Field(min_length=1, max_length=200)
    type: str
    data: PaymentData


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    order_id: str | None = Field(default=None, max_length=36)
