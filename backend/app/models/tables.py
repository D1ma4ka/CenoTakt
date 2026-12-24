from datetime import date, datetime

from sqlalchemy import JSON, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Shop(Base):
    __tablename__ = "shops"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    address: Mapped[str]
    slug: Mapped[str] = mapped_column(unique=True)
    login: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    revision: Mapped[int] = mapped_column(default=0)


class Access(Base):
    __tablename__ = "access"
    digest: Mapped[str] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("shops.id"))
    csrf: Mapped[str]
    expires: Mapped[int]


class Receipt(Base):
    __tablename__ = "receipts"
    id: Mapped[str] = mapped_column(primary_key=True)
    store_id: Mapped[int] = mapped_column(ForeignKey("shops.id"))
    owner: Mapped[str]
    revision: Mapped[int]
    expires: Mapped[int]
    rows: Mapped[list] = mapped_column(JSON)
    result: Mapped[dict | None] = mapped_column(JSON)


class Owned:
    store_id: Mapped[int] = mapped_column(ForeignKey("shops.id"), index=True)


class Product(Owned, Base):
    __table_args__ = (UniqueConstraint("store_id", "gtin"),)
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    producer: Mapped[str]
    pack: Mapped[str | None]
    category: Mapped[str]
    gtin: Mapped[str]
    batches: Mapped[list["Batch"]] = relationship(
        cascade="all,delete-orphan", lazy="selectin", order_by="Batch.id"
    )


class Batch(Base):
    __table_args__ = (UniqueConstraint("product_id", "lot"),)
    lot: Mapped[str | None]
    source: Mapped[str | None]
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


class Link(Owned, Base):
    expires: Mapped[date | None]
    __tablename__ = "links"
    code: Mapped[str] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"))


class Log(Owned, Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(primary_key=True)
    message: Mapped[str]
    at: Mapped[datetime] = mapped_column(default=datetime.now)


class State(Base):
    __tablename__ = "settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    plan: Mapped[dict] = mapped_column(JSON)
    pricing_mode: Mapped[str] = mapped_column(default="rules")
    ledger_ready: Mapped[bool | None]


class Saved(Owned, Base):
    __tablename__ = "scenarios"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    experiment: Mapped[dict] = mapped_column(JSON)


class History(Base):
    store_id: Mapped[int] = mapped_column(ForeignKey("shops.id"), primary_key=True)
    __tablename__ = "history"
    day: Mapped[date] = mapped_column(primary_key=True)
    price: Mapped[int]
    base: Mapped[int]
    batches: Mapped[int]
    expiring: Mapped[int]
    savings: Mapped[int]
    avoided: Mapped[int]


class Movement(Owned, Base):
    """Положительное количество. Знак определяет тип операции."""

    __tablename__ = "movements"
    __table_args__ = (Index("ux_movements_event", "store_id", "event_id", unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[str | None]
    day: Mapped[date] = mapped_column(index=True)
    kind: Mapped[str]
    batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("batches.id", ondelete="SET NULL"), index=True
    )
    lot: Mapped[str]
    gtin: Mapped[str]
    quantity: Mapped[int]
    base: Mapped[int]
    cashback: Mapped[int]
    cost: Mapped[int | None]
    terms: Mapped[dict] = mapped_column(JSON)


class DemandSignal(Owned, Base):
    """Последний предоставленный набор наблюдений для товара магазина."""

    __tablename__ = "demand_signals"
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), primary_key=True
    )
    gtin: Mapped[str]
    category: Mapped[str]
    source: Mapped[str]
    payload: Mapped[dict] = mapped_column(JSON)


class AdviceChange(Owned, Base):
    """Снимок рекомендации и предложения действующей партии после записи."""

    __tablename__ = "advice_changes"
    __table_args__ = (Index("ix_advice_latest", "store_id", "batch_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id", ondelete="CASCADE"))
    at: Mapped[datetime]
    payload: Mapped[dict] = mapped_column(JSON)
