"""Калибровка только по данным до решения, контроль весов и парного сравнения."""

import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from shutil import copytree

import numpy as np
import pytest

pytest.importorskip("catboost", exc_type=ModuleNotFoundError)
pytest.importorskip("sklearn", exc_type=ModuleNotFoundError)

from app.experiment import (
    calibrated,
    evaluate_calibrated,
    observed_world,
    panel_models,
    panel_pricing,
)
from app.experiment.store_world import draw, play
from app.experiment.world import RATES

MODELS = Path(__file__).resolve().parents[2] / "models"


@pytest.fixture(scope="module")
def models():
    return calibrated.load(MODELS / "calibrated")


def test_splits_match_original_world():
    previous = {s for s, _ in observed_world.SPLITS.values()}
    seeds = [s for s, _ in calibrated.SPLITS.values()]
    all_seeds = seeds + [s + 1000 for s in seeds]
    assert len(set(all_seeds)) == len(all_seeds)
    assert previous.isdisjoint(all_seeds)
    ep, panel, streams = calibrated.sample("calibration", 0)
    original, events = draw(seeds[0], 0)
    assert ep == original and panel.store_days == 8 * 28
    np.testing.assert_array_equal(streams.demand, events.demand)
    with pytest.raises(ValueError):
        calibrated.sample("policy", -1)
    with pytest.raises(ValueError):
        evaluate_calibrated.evaluate(MODELS, "demand", None)


def test_weights_and_history(models, tmp_path):
    data = models.calibration
    assert len(data["traffic"]) == len(data["thresholds"]) + 1 == 3
    assert 0 < min(data["traffic"]) and np.all(np.diff(data["traffic"]) > 0)
    for prior in data["priors"].values():
        assert np.all(np.linalg.eigvalsh(prior["cov"]) > 0)
    ep, panel, _ = calibrated.sample("calibration", 3)
    for invalid in [
        None,
        replace(panel, store_days=1400),
        replace(panel, visitors_before=0),
    ]:
        with pytest.raises(ValueError):
            calibrated.decisions(ep, invalid, models)
    folder = copytree(MODELS / "calibrated", tmp_path / "weights")
    path = folder / "calibration.json"
    changed = json.loads(path.read_text())
    changed["traffic"][0] += 1
    path.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="калибровка"):
        calibrated.load(folder)


def test_future_events_are_not_features(models):
    ep, panel, a = calibrated.sample("calibration", 4)
    other, panel_b, b = calibrated.sample("calibration", 4, new_events=3)
    assert not np.array_equal(a.demand, b.demand)
    x = calibrated.decisions(ep, panel, models)
    y = calibrated.decisions(other, panel_b, models)
    for key in panel_models.NAMES:
        assert x[key][0] == y[key][0]
        np.testing.assert_allclose(x[key][1], y[key][1])


def test_six_strategies_and_paired_economics(models):
    previous = panel_models.load(MODELS / "observed")
    sizes = set()
    for i in range(10):
        ep, panel, streams = calibrated.sample("calibration", i)
        if len(ep.supplies) in sizes:
            continue
        sizes.add(len(ep.supplies))
        ctx = calibrated.calibrated_context(ep, panel, models.calibration)
        plans = panel_pricing.optimize(ctx, panel_pricing.curve(ctx))
        current = calibrated.decisions(ep, panel, models)
        original = panel_models.decisions(ep, panel, previous)
        assert current.keys() == set(panel_models.NAMES)
        guarded = plans.index(current["guarded"][0])
        assert plans.revenue[guarded] * 10000 >= plans.revenue.max() * (
            10000 - panel_models.GUARD_BP
        )
        rows = evaluate_calibrated.score(ep, panel, streams, previous, models)
        ledger = play(ep, streams)
        optimal = ledger.rates[ledger.best]
        for prefix, version in (("old_", original), ("new_", current)):
            for name, (rates, forecast) in version.items():
                assert all(r in RATES for r in rates)
                assert np.all((0 <= forecast) & (forecast <= ctx.stocks))
                row = rows[prefix + name]
                assert row["profit"] == ledger.profit[ledger.index(rates)]
                assert row["exact"] <= row["hits"] <= row["lots"] == len(ep.supplies)
                assert row["hits"] == (20 * abs(optimal - rates) <= 100 - optimal).sum()
    assert sizes == {1, 2}


def test_selection_uses_validation():
    report = json.loads((MODELS / "calibrated" / "validation.json").read_text())
    totals = {
        ("all", k): {key: Decimal(v[key]) for key in ("hits", "profit", "cashback")}
        for k, v in report["scores"]["all"].items()
    }
    assert evaluate_calibrated.choose(totals) == report["selection"]
