from collections import Counter
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D

import numpy as np
import pytest

from app.experiment.store import _block, compare, policies, score
from app.experiment.store_world import Episode, Streams, generate, play
from app.experiment.world import RATES, TRIALS
from app.modules.pricing.demand import Market
from app.modules.pricing.risk import Evidence
from app.modules.pricing.risk_v2 import Supply


def example():
    today = date(2027, 1, 1)
    tomorrow = today + timedelta(days=1)
    a = Evidence(D(100), D(60), today, today, today, "Хлеб", 5, None, 0)
    b = replace(a, expires=tomorrow, stock=4)
    episode = Episode((Supply(a), Supply(b, tomorrow)), Market())
    # Пять покупателей в первый день, три во второй. Первый товар второй партии вернули.
    demand = np.broadcast_to(np.array([5, 3])[:, None, None], (2, TRIALS, len(RATES)))
    refunds = (np.zeros((TRIALS, 6), dtype=int), np.tile([0, 1, 1, 1, 1], (TRIALS, 1)))
    return episode, Streams("normal", (today, tomorrow), demand, refunds)


def test_delivery_returns_waste_and_money():
    episode, streams = example()
    ledger = play(episode, streams)
    assert ledger.best == 0
    assert len(ledger.rates) == 121
    rows = score(episode, ledger, *policies(episode))
    for name, row in rows.items():
        assert row["supplied"] == row["sold"] + row["waste"] == 9 * TRIALS
        assert row["gross"] == 8 * TRIALS
        assert row["returned"] == row["expired"] == TRIALS
        assert row["profit"] == row["checkout"] - row["cashback"] - 540 * TRIALS
        assert row["loss"] == rows["oracle"]["profit"] - row["profit"] >= 0
        if name != "fixed":
            assert row["checkout"] == 700 * TRIALS
    assert rows["base"]["profit"] == 160 * TRIALS
    assert rows["fixed"]["cashback"] == 0
    assert rows["fixed"]["discount"] == 105 * TRIALS
    assert rows["fixed"]["profit"] == 55 * TRIALS


def test_competing_lots_cannot_serve_a_customer_twice():
    episode, streams = example()
    a, b = episode.supplies
    episode = replace(episode, supplies=(a, Supply(b.lot)))
    demand = np.zeros_like(streams.demand)
    demand[0, :, :] = 3
    demand[0, :, 3:] = 4
    ledger = play(episode, replace(streams, demand=demand))
    assert np.all(ledger.gross.sum(axis=1) <= 4 * TRIALS)
    assert ledger.gross[0].tolist() == [3 * TRIALS, 0]
    assert ledger.gross[ledger.index([0, 15])].tolist() == [0, 4 * TRIALS]
    # Та же акция на первую партию сохраняет четыре продажи без возврата.
    assert ledger.profit[ledger.index([15, 0])] == ledger.profit[ledger.best]


def test_no_early_sale_or_sale_after_expiry():
    episode, streams = example()
    demand = np.zeros_like(streams.demand)
    demand[0] = 100
    ledger = play(episode, replace(streams, demand=demand))
    assert ledger.gross[0].tolist() == [5 * TRIALS, 0]
    demand[0] = 0
    demand[1] = 100
    ledger = play(episode, replace(streams, demand=demand))
    assert ledger.gross[0].tolist() == [0, 4 * TRIALS]


def test_missing_recommendation_is_a_miss_even_at_base():
    episode, streams = example()
    chosen, decisions = policies(episode)
    chosen["risk-1.0"] = [
        rec.model_copy(update={"price": None, "saving": None})
        for rec in chosen["risk-1.0"]
    ]
    result = score(episode, play(episode, streams), chosen, decisions)
    assert result["risk-1.0"]["hits"] == 0
    assert result["risk-1.0"]["missing"] == 2
    assert result["risk-1.0"]["profit"] == result["base"]["profit"]


def test_reproducibility_and_sharding():
    with pytest.raises(ValueError):
        generate("test", 0)
    with pytest.raises(ValueError):
        compare(count=0)
    whole, _ = _block(("dev", 0, 6, None))
    left, _ = _block(("dev", 0, 3, None))
    right, _ = _block(("dev", 3, 6, None))
    for key, row in whole.items():
        combined = Counter(left.get(key, {}))
        combined.update(right.get(key, {}))
        assert combined == row
    report = compare(count=33, example=2)
    assert report == compare(count=33, workers=2, example=2)
    assert report["scores"]["all"]["oracle"]["hit_percent"] == "100.000"
    assert report["scores"]["all"]["risk-2.0"]["missing"] == 0
