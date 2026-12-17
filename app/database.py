import os
from pathlib import Path

from fastapi import Request
from sqlalchemy import URL, create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


def make_engine(db_path: Path | str | None = None):
    database = str(db_path if db_path is not None else os.getenv("EXPIM_DB_PATH", "data/expim.db"))
    options = {"poolclass": StaticPool} if database == ":memory:" else {}
    engine = create_engine(
        URL.create("sqlite", database=database),
        connect_args={"check_same_thread": False, "autocommit": False},
        **options,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _):
        autocommit = connection.autocommit
        connection.autocommit = True
        try:
            connection.execute("PRAGMA foreign_keys=ON").close()
        finally:
            connection.autocommit = autocommit

    return engine


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db(request: Request):
    with request.app.state.session_factory() as session:
        yield session
