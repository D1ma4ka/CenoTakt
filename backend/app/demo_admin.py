"""Локальная установка или смена пароля демомагазина."""

from getpass import getpass

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.api.auth import hasher
from app.core.database import engine
from app.models.tables import Access, Shop


def set_password(db, password):
    shop = db.get(Shop, 1)
    if not shop or shop.slug != "demo" or len(password.strip()) < 8:
        raise ValueError("Нужны миграция и пароль от 8 символов")
    shop.login = "demo"
    shop.password_hash = hasher.hash(password)
    db.execute(delete(Access).where(Access.store_id == 1))
    db.commit()


if __name__ == "__main__":
    with Session(engine) as db:
        set_password(db, getpass("Новый пароль для demo: "))
