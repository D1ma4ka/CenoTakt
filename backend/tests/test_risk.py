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


def test_forecast_uses_only_observed_pace_and_same_recommendation():
    from app.modules.pricing.risk import assess

    advice, f = assess(lot)
    assert advice == recommend(lot)
    assert 0 < f["sales_p10"] <= f["sales"] <= f["sales_p90"] <= lot.stock
    assert f["sales"] + f["waste"] == lot.stock
    baseline = assess(replace(lot, cap=D(0)))[1]
    assert f["without_cashback"] == {k: baseline[k] for k in ("sales", "profit")}
    assert assess(replace(lot, sold=None))[1] is None
    assert assess(replace(lot, stock=0))[1] is None
    zero = assess(replace(lot, sold=0))[1]
    assert zero["profit"] == -lot.cost * lot.stock
    assert zero["cashback"] == zero["sales"] == 0


def test_excess_demand_respects_ceiling_and_does_not_add_unnecessary_cashback():
    from app.modules.pricing.risk import assess

    item = replace(lot, sold=150, stock=5)
    assert recommend(item).saving == 0
    advice, forecast = assess(replace(item, ceiling=D("85.00")))
    assert advice.price == D("85.00")
    assert forecast["sales"] == forecast["without_cashback"]["sales"] == item.stock
    assert forecast["waste"] == 0
