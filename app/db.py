"""Database engine, session factory and schema creation."""
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from . import config

engine = create_engine(config.DATABASE_URL, pool_size=10, max_overflow=20, pool_pre_ping=True)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    """One session per request. Services commit explicitly; anything else is rolled back."""
    with SessionLocal() as session:
        yield session


def init_db() -> None:
    from . import models  # noqa: F401  (registers the tables)

    # The advisory lock stops two processes creating tables at the same time.
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(727274)"))
        Base.metadata.create_all(conn)
