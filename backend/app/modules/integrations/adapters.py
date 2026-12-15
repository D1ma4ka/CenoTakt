from typing import Protocol


class Retail(Protocol):
    def inventory(self) -> list[dict]: ...


class Checkout(Protocol):
    def verify(self, receipt_id: str) -> bool: ...


class Bank(Protocol):
    def benefit(self, gtin: str, amount_cents: int) -> int: ...


class ExternalAPI(Protocol):
    def status(self) -> str: ...


def statuses(dialect):
    return {
        "Сервер FastAPI": "Локально",
        f"База данных · {dialect}": "Локально" if dialect == "sqlite" else "Настроено",
        "Система маркировки": "Демо",
        "Торговые сети": "Не подключено",
        "Кассовые системы": "Не подключено",
        "Банковские сервисы": "Не подключено",
        "Внешние API": "Требует настройки",
    }
