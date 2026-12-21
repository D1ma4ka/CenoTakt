import re
from datetime import datetime
from typing import Protocol

from app.schemas.base import Data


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
    """GS1 HRI или машинная запись с GS после поля переменной длины."""
    text = (
        code.strip(" \t\r\n")
        .removeprefix("]d2")
        .removeprefix("\x1d")
        .removesuffix("\x1d")
    )
    if text.startswith("(01)"):
        match = re.fullmatch(
            r"\(01\)([0-9]{14})(?:\(17\)([0-9]{6}))?\(21\)([!-~]{1,20}?)(?:\(17\)([0-9]{6}))?",
            text,
        )
    else:
        match = re.fullmatch(
            r"01([0-9]{14})(?:17([0-9]{6}))?21([!-~]{1,20})(?:\x1d17([0-9]{6}))?", text
        )
    if not match:
        raise ValueError("Нужны GTIN (01), серия (21) и необязательная дата (17)")
    gtin, early, serial, late = match.groups()
    if (early and late) or re.search(r"\([0-9]{2,4}\)", serial):
        raise ValueError("Неоднозначная серия или повтор даты")
    stamp = early or late
    try:
        expiry = (
            datetime.strptime("20" + stamp, "%Y%m%d").date().isoformat()
            if stamp
            else None
        )
    except ValueError:
        raise ValueError("Некорректная дата в коде") from None
    return Mark(gtin=valid(gtin), serial=serial, expiry=expiry)
