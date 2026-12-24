"""Разбиение, доступные признаки, перенос весов и экономика магазина."""

from dataclasses import replace
from decimal import Decimal
from itertools import combinations
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("catboost", exc_type=ModuleNotFoundError)
pytest.importorskip("sklearn", exc_type=ModuleNotFoundError)
pytest.importorskip("pyarrow", exc_type=ModuleNotFoundError)

import pandas as pd

from app.experiment import benchmark_ml, cashback, fresh, training
from app.experiment.store_world import SPLITS, generate
from app.experiment.world import RATES
from app.modules.pricing.demand import Observation

FOLDER = Path(__file__).resolve().parents[2] / "models" / "v3"


def sample():
    return pd.DataFrame(
        {
            "date": pd.date_range("2024-06-01", periods=16),
            "product_id": 1,
            "store_id": 6,
            "holiday": 0,
            "hours_sale_sum": np.arange(16, dtype=float),
            "stock_on_hand": 0,
            "is_promotion": 0,
            "selling_price": 1.0,
        }
    )


def test_disjoint_stores_and_fresh_seeds():
    groups = fresh.split_stores(range(290))
    assert list(map(len, groups.values())) == [203, 29, 29, 29]
    for a, b in combinations(groups.values(), 2):
        assert not set(a) & set(b)
    seeds = [seed for seed, _ in cashback.SAMPLES.values()]
    assert len(set(seeds)) == len(seeds) and not set(seeds) & set(SPLITS.values())
    for name in ("validation", "test"):
        with pytest.raises(ValueError):
            cashback.examples(name)


def test_no_today_or_future_leakage():
    df = sample()

    def today():
        return fresh.prepare(df, "2024-06-15", "2024-06-15")

    x, y, _ = today()
    df.loc[14:, ["hours_sale_sum", "selling_price", "is_promotion"]] = [100, 0.2, 1]
    other, actual, _ = today()
    np.testing.assert_array_equal(x, other)
    assert y.item() == 14 and actual.item() == 100
    assert fresh.baseline(x).item() == 10


@pytest.mark.parametrize("key", training.FACTORIES)
def test_saved_forecast_needs_no_tomorrow_facts(key):
    history = sample()
    folder = FOLDER / "fresh"
    x, _, _ = fresh.prepare(history, "2024-06-15", "2024-06-15")
    pred = training.load(folder, key, fresh.TASK, fresh.FEATURES).predict(x)[0]
    result = fresh.next_day(folder, history.iloc[:14], holiday=0, key=key)
    assert result["date"] == "2024-06-15"
    assert result["normalized_sales"] == pytest.approx(pred)
    lo, hi = result["interval90"]
    assert 0 <= lo <= pred <= hi
    with pytest.raises(ValueError):
        fresh.next_day(folder, history.iloc[:13], holiday=0, key=key)


def test_stockouts_and_incomplete_histories():
    df = sample()
    df.loc[14, "stock_on_hand"] = 3
    x, y, stats = fresh.prepare(df, "2024-06-15", "2024-06-16")
    assert (
        len(y) == stats["stockouts"] == 1
        and x[0, fresh.FEATURES.index("out1")] == 3 / 16
    )
    for bad in (df.drop(8), pd.concat([df, df])):
        with pytest.raises(ValueError):
            fresh.prepare(bad, "2024-06-15", "2024-06-16")
    other = sample().assign(store_id=7, hours_sale_sum=9.0)
    x, _, _ = fresh.prepare(pd.concat([sample(), other]), "2024-06-15", "2024-06-15")
    np.testing.assert_array_equal(fresh.baseline(x), [10, 9])


def test_portable_weights_and_schema(tmp_path):
    x = np.arange(100).reshape(-1, 1)
    weights = training.fit(tmp_path, "fixture", ("x",), "linear", x, 3 * x.ravel())
    np.testing.assert_allclose(weights.predict([[2], [3]]), [6, 9])
    with pytest.raises(ValueError):
        weights.predict([[np.nan]])
    for task, schema in (("other", ("x",)), ("fixture", ("z",))):
        with pytest.raises(ValueError):
            training.load(tmp_path, "linear", task, schema)
    (tmp_path / "linear.npz").write_bytes(b"broken")
    with pytest.raises(ValueError):
        training.load(tmp_path, "linear", "fixture", ("x",))


def episode_with_history():
    episode, _ = generate("dev", 0)
    a = episode.supplies[0]
    today = a.lot.today
    data = tuple(Observation(today - i * cashback.DAY, 8) for i in range(1, 8))
    return replace(episode, supplies=(a,), market=replace(episode.market, history=data))


def test_cashback_optimization_and_caps():
    episode = episode_with_history()
    a = episode.supplies[0]
    episode = replace(
        episode, supplies=(replace(a, lot=replace(a.lot, stock=10, cap=Decimal(10))),)
    )
    segments = cashback.windows(episode)
    flow = np.full((1, 1, len(RATES)), cashback.SCALE)
    flow[:, :, 2:] = 8 * cashback.SCALE
    flow[:, :, 3:] = 12 * cashback.SCALE
    chosen = cashback.optimize(episode, segments, flow)
    assert (
        chosen.rates == (10,) and chosen.sales.item() == 8 and chosen.expiry.item() == 1
    )
    flat = cashback.optimize(
        episode, segments, np.full_like(flow, 100 * cashback.SCALE)
    )
    assert flat.rates == (0,) and flat.sales.item() == 10 and flat.expiry.item() == 0


def test_no_double_count_for_competing_supplies():
    episode = episode_with_history()
    a = episode.supplies[0]
    episode = replace(episode, supplies=(a, a))
    segments = cashback.windows(episode)
    flow = np.full((1, 3, len(RATES)), 2 * cashback.SCALE)
    plan = cashback.optimize(episode, segments, flow)
    assert plan.rates == (0, 0) and plan.sales.tolist() == [2, 0]


def test_saved_synthetic_plans_and_monotonicity():
    episode = episode_with_history()
    segments = cashback.windows(episode)
    for model in cashback.load_all(FOLDER / "cashback").values():
        flows = cashback.forecast(segments, *model)
        assert flows.shape == (1, len(cashback.LEVELS), len(RATES))
        assert np.all(np.diff(flows, axis=2) >= 0)
        plan = cashback.optimize(episode, segments, flows)
        assert 0 <= plan.sales.item() <= episode.supplies[0].lot.stock
        assert 0 <= plan.expiry.item() <= 1


def test_short_history_uses_math_without_calling_ml():
    episode, streams = generate("dev", 0)
    supplies = tuple(
        replace(s, lot=replace(s.lot, sold=None, observed=0)) for s in episode.supplies
    )
    short = replace(
        episode, supplies=supplies, market=replace(episode.market, history=())
    )
    scores = benchmark_ml.assess(short, streams, {"linear": None})
    assert scores["linear"]["fallback"] == 1
    for field in ("profit", "cashback", "waste", "hits"):
        assert scores["linear"][field] == scores["risk-2.0"][field]
