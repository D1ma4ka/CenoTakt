from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.modules.pricing.risk import Evidence, recommend

today = date(2026, 1, 1)
lot = Evidence(
    D("100.01"), D(60), today - timedelta(days=8), today, today, "Хлеб", 50, 12, 3
)


def test_bounds():
    r = recommend(lot)
    assert r.status == "ok" and D("50.01") <= r.price < lot.base
    assert r.price + r.saving == lot.base
    assert recommend(replace(lot, cap=D(0))).saving == 0
    assert recommend(replace(lot, ceiling=D("50.01"))).price == D("50.01")
    assert recommend(replace(lot, floor=D(97))).price >= 97
    assert recommend(replace(lot, cost=D(100))).price == r.price
    with pytest.raises(ValueError):
        recommend(replace(lot, ceiling=D(50)))


def test_availability():
    for x in [
        replace(lot, expires=None),
        replace(lot, stock=0),
        replace(lot, conflict=True),
        replace(lot, expires=today - timedelta(days=1)),
    ]:
        r = recommend(x)
        assert r.status == "unavailable" and r.price is r.saving is None
    assert recommend(replace(lot, sold=None, observed=2)).status == "fallback"
    assert recommend(replace(lot, sold=0)).saving == 0
    assert recommend(replace(lot, stock=1)).saving == 0
