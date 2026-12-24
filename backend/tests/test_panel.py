"""Временные границы, независимость сигналов и совместное ценообразование."""

from dataclasses import fields, replace
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("catboost", exc_type=ModuleNotFoundError)
pytest.importorskip("sklearn", exc_type=ModuleNotFoundError)

from app.experiment import cashback, direct, evaluate_panel, panel_models, panel_pricing
from app.experiment.observed_world import SPLITS, Panel, sample
from app.experiment.panel_size import subset
from app.experiment.store_world import draw, play
from app.experiment.world import RATES

MODELS = Path(__file__).resolve().parents[2] / "models"


@pytest.fixture(scope="module")
def weights():
    return panel_models.load(MODELS / "observed")


def test_splits_and_original_world():
    old = {seed for seed, _ in (*cashback.SAMPLES.values(), *direct.SPLITS.values())}
    new = {seed for seed, _ in SPLITS.values()}
    assert len(new) == len(SPLITS) and not old.intersection(new)
    ep, _, s = sample("dev", 2)
    baseline, events = draw(SPLITS["dev"][0], 2)
    assert ep == baseline and s.days == events.days
    np.testing.assert_array_equal(s.demand, events.demand)
    assert int(s.demand.sum()) == 41595
    ledger = play(ep, s)
    assert ledger.best == 84 and ledger.profit[ledger.best] == -104134
    with pytest.raises(ValueError):
        sample("dev", SPLITS["dev"][1])


def test_future_replacement_preserves_decisions(weights):
    assert [f.name for f in fields(Panel)] == [
        "sales",
        "store_days",
        "visitors_before",
        "visitors_reference",
    ]
    ep, p, s = sample("dev", 2)
    other, q, t = sample("dev", 2, new_events=12)
    assert not np.array_equal(s.demand, t.demand)
    assert (
        ep == other
        and p.visitors_before == q.visitors_before
        and p.visitors_reference == q.visitors_reference
    )
    np.testing.assert_array_equal(p.sales, q.sales)
    a = panel_models.decisions(ep, p, weights)
    b = panel_models.decisions(other, q, weights)
    for k in a:
        assert a[k][0] == b[k][0]
        np.testing.assert_allclose(a[k][1], b[k][1])


def test_stress_changes_only_observations():
    ep, panel, s = sample("dev", 2)
    for mode in ("small", "shift"):
        other, changed, t = sample("dev", 2, **{mode: True})
        assert other == ep and changed.visitors_before != panel.visitors_before
        np.testing.assert_array_equal(s.demand, t.demand)
        for a, b in zip(s.refunds, t.refunds, strict=True):
            np.testing.assert_array_equal(a, b)


@pytest.mark.parametrize("index", [0, 2])
def test_forecast_contract(index, weights):
    ep, p, s = sample("dev", index)
    ctx = panel_pricing.describe(ep, p)
    factor = panel_pricing.curve(ctx)
    np.testing.assert_allclose(factor[[0, 6, 10]], np.r_[1, 1 + ctx.lifts])
    options = panel_pricing.optimize(ctx, factor)
    assert len(options.rates) == len(RATES) ** len(ep.supplies)
    assert np.all(options.sales >= 0) and np.all(options.sales <= ctx.stocks)
    assert options.revenue[options.order[0]] == options.revenue.max()
    results = panel_models.decisions(ep, p, weights)
    assert results.keys() == set(panel_models.NAMES)
    selected = options.index(results["guarded"][0])
    assert options.revenue[selected] * 10000 >= options.revenue.max() * (
        10000 - panel_models.GUARD_BP
    )
    scores = evaluate_panel.score(ep, p, s, weights)
    ledger = play(ep, s)
    for name, (rates, _) in results.items():
        row = scores["new_" + name]
        assert row["profit"] == ledger.profit[ledger.index(rates)]
        assert row["exact"] <= row["hits"] <= row["lots"] == len(rates)


def test_invalid_panel_or_ineligible_lot():
    ep, p, _ = sample("dev", 0)
    for invalid in [
        None,
        replace(p, visitors_reference=0),
        replace(p, sales=-p.sales),
        replace(p, sales=np.zeros_like(p.sales)),
    ]:
        with pytest.raises(ValueError):
            panel_pricing.describe(ep, invalid)
    a = ep.supplies[0]
    for lot in (
        replace(a.lot, cap=Decimal(25)),
        replace(a.lot, stock=0),
        replace(a.lot, conflict=True),
    ):
        with pytest.raises(ValueError):
            panel_pricing.describe(replace(ep, supplies=(replace(a, lot=lot),)), p)


def test_no_competing_double_purchase():
    ep, p, _ = sample("dev", 2)
    ctx = replace(
        panel_pricing.describe(ep, p), volume=np.array([0, 5, 0]), stocks=(70, 70)
    )
    plans = panel_pricing.optimize(ctx, np.ones(len(RATES)))
    assert np.allclose(plans.sales.sum(axis=1), 5, atol=0.0001)
    assert plans.rates_at(plans.order[0]) == (0, 0)
    assert plans.sales[0, 1] == 0


def test_paired_interval_is_by_episode():
    result = evaluate_panel.intervals([[2, 2, 1]] * 3)
    assert result == {"hit_ci95_pct": [100, 100], "gain_ci95_pp": [50, 50]}


def test_smaller_panel_preserves_units_and_only_removes_observations():
    _, panel, _ = sample("stress", 0)
    for shops in (5, 8, 10, 20):
        x = subset(panel, 0, shops)
        assert x.store_days == 28 * shops
        assert 0 < x.visitors_before <= panel.visitors_before
        assert 0 < x.visitors_reference <= panel.visitors_reference
        assert np.all((0 <= x.sales) & (x.sales <= panel.sales))
        np.testing.assert_array_equal(x.sales, subset(panel, 0, shops).sales)
    with pytest.raises(ValueError):
        subset(panel, 0, 0)
