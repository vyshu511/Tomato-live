"""Register and log in. Admins are only created from environment variables."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import APIError
from ..models import User
from ..schemas import Login, Register
from ..security import hash_password, make_token, verify_password
from ..services.ratelimit import limit

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _session(user: User) -> dict:
    return {"id": user.id, "role": user.role, "token": make_token(user.id, user.role)}


@router.post("/register", status_code=201, dependencies=[Depends(limit("register"))])
def register(body: Register, db: Session = Depends(get_db)):
    if body.role == "restaurant" and not body.location:
        raise APIError(422, "VALIDATION_ERROR", "Restaurants need a location")
    shop = body.location if body.role == "restaurant" else None
    user = User(email=body.email.lower(), password_hash=hash_password(body.password),
                role=body.role, capacity=body.capacity if body.role == "rider" else None,
                lat=shop.lat if shop else None, lng=shop.lng if shop else None)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        raise APIError(409, "EMAIL_TAKEN", "Email already registered")
    return _session(user)


@router.post("/login", dependencies=[Depends(limit("login"))])
def login(body: Login, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash):
        raise APIError(401, "BAD_CREDENTIALS", "Wrong email or password")
    return _session(user)
