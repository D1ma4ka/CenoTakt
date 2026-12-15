import re
from datetime import datetime
from typing import Protocol

from app.modules.pricing.engine import Data


class Mark(Data):
    gtin: str
    serial: str
    expiry: str | None = None


class Decoder(Protocol):
    def decode(self, image: bytes) -> str: ...


class MarkingService(Protocol):
    def lookup(self, mark: Mark) -> dict: ...


def check_digit(body: str) -> str:
    return str(
        -sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
        % 10
    )


def valid(gtin: str) -> str:
    if not re.fullmatch(r"[0-9]{14}", gtin) or gtin[-1] != check_digit(gtin[:-1]):
        raise ValueError("Нужен GTIN из 14 цифр с верной контрольной цифрой")
    return gtin


def parse(code: str) -> Mark:
    match = re.fullmatch(
        r"\(01\)([0-9]{14})\(21\)([A-Za-z0-9._-]{1,20})(?:\(17\)([0-9]{6}))?",
        code.strip(),
    )
    if not match:
        raise ValueError(
            "Ожидается демоформат (01)GTIN(21)серия с необязательным (17)ГГММДД"
        )
    gtin, serial, date = match.groups()
    try:
        expiry = (
            datetime.strptime("20" + date, "%Y%m%d").date().isoformat()
            if date
            else None
        )
    except ValueError:
        raise ValueError("Некорректная дата в коде") from None
    return Mark(gtin=valid(gtin), serial=serial, expiry=expiry)
