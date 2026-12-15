import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session

root = Path(__file__).resolve().parents[3]
load_dotenv(root / ".env")
url = os.getenv("DATABASE_URL") or f"sqlite:///{root / 'data/cenotakt.sqlite'}"
engine = create_engine(url)

if engine.dialect.name == "sqlite":

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, record):
        connection.execute("PRAGMA foreign_keys=ON")


class Base(DeclarativeBase):
    pass


def database():
    with Session(engine) as session:
        yield session
