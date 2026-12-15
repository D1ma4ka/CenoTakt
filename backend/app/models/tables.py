from datetime import date, datetime

from sqlalchemy import JSON, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    producer: Mapped[str]
    category: Mapped[str]
    gtin: Mapped[str] = mapped_column(unique=True)
    batches: Mapped[list["Batch"]] = relationship(
        cascade="all,delete-orphan", lazy="selectin", order_by="Batch.id"
    )


class Batch(Base):
    __tablename__ = "batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    made: Mapped[date]
    expires: Mapped[date]
    base: Mapped[int]
    cost: Mapped[int]
    quantity: Mapped[int]


class Link(Base):
    __tablename__ = "links"
    code: Mapped[str] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"))


class Log(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    message: Mapped[str]
    at: Mapped[datetime] = mapped_column(default=datetime.now)


class State(Base):
    __tablename__ = "settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan: Mapped[dict] = mapped_column(JSON)


class Saved(Base):
    __tablename__ = "scenarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    experiment: Mapped[dict] = mapped_column(JSON)


class History(Base):
    __tablename__ = "history"
    day: Mapped[date] = mapped_column(primary_key=True)
    price: Mapped[int]
    base: Mapped[int]
    batches: Mapped[int]
    expiring: Mapped[int]
    savings: Mapped[int]
    avoided: Mapped[int]
