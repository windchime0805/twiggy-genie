from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session

from app.config import get_settings


class Base(DeclarativeBase):
    pass


@lru_cache
def get_engine():
    # prepare_threshold=None: Neon's pooled endpoint does not mix well with
    # server-side prepared statements. pre_ping replaces dropped connections.
    return create_engine(
        get_settings().sqlalchemy_url,
        pool_pre_ping=True,
        connect_args={"prepare_threshold": None},
    )


def new_session() -> Session:
    return Session(get_engine(), expire_on_commit=False)


def get_db():
    """FastAPI dependency: one session per request."""
    with new_session() as db:
        yield db
