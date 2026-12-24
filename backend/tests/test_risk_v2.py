from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.modules.pricing.demand import (
    Market,
    Observation,
    calendar,
    estimate,
    remaining,
)
from app.modules.pricing.risk import Evidence
from app.modules.pricing.risk_v2 import Supply, optimize
from app.services.demo import GROUPS

TODAY = date(2027, 7, 1)
DAY = timedelta(days=1)
LOT = Evidence(D("100.01"), D(60), TODAY - 6 * DAY, TODAY, TODAY, "Хлеб", 60, 12, 3)


def one(lot=LOT, **kwargs):
    return optimize([Supply(lot)], Market(**kwargs))[0]


def test_category_and_calendar():
    for label, *_ in GROUPS:
        assert estimate([replace(LOT, category=label)], Market()).known_category
    assert estimate([replace(LOT, category="Молочные продукты")], Market()) == estimate(
        [replace(LOT, category="молочные")], Market()
    )
    assert not estimate([replace(LOT, category="Неизвестная")], Market()).known_category
    assert remaining(8) == 1 and remaining(22) == 0
    assert remaining(8) > remaining(13) > remaining(17) > remaining(21)
    assert calendar(TODAY, 0) != calendar(TODAY + DAY, 0)
    assert calendar(TODAY, 30) > calendar(date(2027, 1, 1), 30)
    assert one(hour=17).reference.sales < one().reference.sales


def test_history_is_past_only_and_compensates_promotions():
    yesterday = Observation(TODAY - DAY, 8)
    for history in [
        (yesterday, yesterday),
        (Observation(TODAY, 10),),
        (Observation(TODAY + DAY, 1),),
    ]:
        with pytest.raises(ValueError):
            one(history=history)
    plain = one(history=(yesterday,))
    promo = one(history=(replace(yesterday, rate=D(".3")),))
    assert promo.reference.sales < plain.reference.sales
    assert (
        one(history=(replace(yesterday, sold_out=True),)).recommendation.status
        == "fallback"
    )
    missing = one(replace(LOT, sold=None, observed=0))
    zero = one(replace(LOT, sold=0))
    assert (
        missing.recommendation.status == "fallback"
        and zero.recommendation.status == "ok"
    )
    assert 0 < zero.reference.sales < missing.reference.sales


def test_cost_funding_uncertainty_and_bounds():
    decision = one()
    r, f = decision.recommendation, decision.forecast
    assert D("50.01") <= r.price < LOT.base and r.price + r.saving == LOT.base
    assert f.low <= f.sales <= f.high <= LOT.stock
    assert 0 <= f.expiry_probability <= 1
    assert f.profit >= decision.reference.profit
    assert one(replace(LOT, cost=D(61))).forecast.profit == f.profit - LOT.stock
    assert one(store_share=D(0)).forecast.cashback == 0
    assert one(return_rate=D(1)).forecast.profit == -LOT.stock * LOT.cost
    assert one(elasticity=D(0)).recommendation.saving == 0
    assert one(replace(LOT, cap=D(0))).recommendation.saving == 0
    assert one(replace(LOT, floor=D(95))).recommendation.price >= 95
    assert one(replace(LOT, ceiling=D(65))).recommendation.price <= 65
    with pytest.raises(ValueError):
        one(replace(LOT, ceiling=D(50)))
    with pytest.raises(ValueError):
        one(store_share=D("1.01"))


def test_fast_sales_or_unavailable():
    sold = one(replace(LOT, stock=1))
    assert sold.reference.expiry_probability <= D(".1")
    assert sold.recommendation.saving == 0
    assert one(hour=22).recommendation.status == "unavailable"
    bad = [
        replace(LOT, expires=None),
        replace(LOT, expires=TODAY - DAY),
        replace(LOT, conflict=True),
        replace(LOT, stock=0),
    ]
    decisions = optimize([Supply(lot) for lot in [*bad, LOT]])
    for d in decisions[:-1]:
        assert d.forecast is None and d.recommendation.price is None
        assert d.recommendation.status == "unavailable"
    assert decisions[-1] == one()


def test_shared_flow_fefo_and_delivery():
    item = replace(LOT, cap=D(0))
    later = replace(item, expires=TODAY + DAY)
    market = Market(history=(Observation(TODAY - DAY, 9),))
    only = optimize([Supply(later)], market)[0]
    pair = optimize([Supply(later), Supply(item)], market)
    # Более ранняя партия забирает весь поток первого дня, остаток достаётся второй.
    assert pair[1].forecast.sales == one(item, history=market.history).forecast.sales
    assert sum(d.forecast.sales for d in pair) == only.forecast.sales
    tomorrow = optimize([Supply(later, TODAY + DAY)], market)[0]
    assert pair[0].forecast.sales == tomorrow.forecast.sales
    with pytest.raises(ValueError):
        optimize([Supply(item, TODAY + DAY)], market)
    with pytest.raises(ValueError):
        optimize([Supply(item), Supply(replace(item, category="Мясо"))], market)


def test_large_group_does_not_duplicate_demand():
    item = replace(LOT, stock=50, cap=D(0))
    market = Market(history=(Observation(TODAY - DAY, 8),))
    decisions = optimize([Supply(item)] * 4, market)
    assert (
        sum(d.forecast.sales for d in decisions)
        == optimize([Supply(item)], market)[0].forecast.sales
    )


def test_equal_economic_plans_do_not_abandon_earlier_lot():
    # Обе партии превышают даже верхний прогноз. Расходы при одинаковой
    # эффективной цене не зависят от того, из какой партии ушла единица.
    first = replace(LOT, stock=300)
    second = replace(first, expires=TODAY + DAY, sold=None, observed=0)
    for supplies, early in [
        ([Supply(first), Supply(second)], 0),
        ([Supply(second), Supply(first)], 1),
    ]:
        decisions = optimize(supplies)
        assert decisions[early].forecast.sales > 0
        assert (
            decisions[early].recommendation.price
            <= decisions[1 - early].recommendation.price
        )
