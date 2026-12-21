from datetime import date

import pytest
from fastapi import HTTPException

from app.modules.datamatrix.parser import parse
from app.receiving.documents import extract
from app.receiving.examples import make


def test_files(tmp_path):
    day = date(2026, 1, 1)
    make(tmp_path, day)

    def rows(name):
        return extract((tmp_path / name).read_bytes(), name, day)

    a = rows("delivery.xlsx")
    assert a == rows("delivery.pdf")
    assert [r["codes_count"] for r in a] == [2, 1]
    assert all(r["status"] == "ok" for r in a)
    assert rows("next.pdf")[0]["status"] == "ok"
    for name in ("bad-count.xlsx", "bad-date.pdf"):
        assert rows(name)[0]["status"] == "error"
    with pytest.raises(HTTPException):
        extract(b"PK", "a.pdf", day)


def test_gs1():
    tag = parse("]d2010000000000001721Ab+!%/z\x1d17270131")
    assert tag.serial == "Ab+!%/z" and tag.expiry == "2027-01-31"
    assert tag == parse("(01)00000000000017(17)270131(21)Ab+!%/z")
    assert parse("(01)00000000000017(21)Ab+!%/z").expiry is None
    with pytest.raises(ValueError):
        parse("010000000000001721A\x1d102")


def test_pictures_and_sources(tmp_path):
    from openpyxl import load_workbook
    from openpyxl.drawing.image import Image

    day = date.today()
    make(tmp_path, day)
    path = tmp_path / "delivery.xlsx"
    book = load_workbook(path)
    sheet = book.active
    sheet["L2"] = 1
    sheet["M2"] = "@"
    sheet.add_image(Image(tmp_path / "sample.png"), "M2")
    sheet["F2"] = None
    sheet["C2"] = "Молоко"
    sheet["I2"] = None
    book.save(path)
    r = extract(
        path.read_bytes(), path.name, day, {("00000000000017", "A"): day.isoformat()}
    )[0]
    assert r["source"] == "lot" and r["status"] == "ok"
    assert r["category"] == "Молочные" and r["gtin"].startswith("00")
    assert r["codes"] == ["00000000000017:DEMO-A"]
    sheet["J2"] = "=2+2"
    book.save(path)
    with pytest.raises(HTTPException) as error:
        extract(path.read_bytes(), path.name, day)
    assert error.value.status_code == 422
