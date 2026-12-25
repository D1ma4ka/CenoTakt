"""Достоверность калибровки и независимость эталона оставшегося дня."""

import json
from dataclasses import replace
from decimal import Decimal as D
from shutil import copytree

import numpy as np
import pytest

pytest.importorskip("catboost", exc_type=ModuleNotFoundError)
pytest.importorskip("sklearn", exc_type=ModuleNotFoundError)

from app.experiment import adaptive_eval as check
from app.experiment import intraday, traffic_fit
from app.experiment.acceptance import SEED as OLD_SEED
from app.experiment.store_world import play
from app.experiment.world import RATES, TRIALS
from app.modules.pricing import adaptive, live, release


@pytest.fixture(scope="module")
def model():
    return release.load(release.DEFAULT)


def test_separate_samples_and_common_flows():
    seeds = [
        intraday.SEED,
        OLD_SEED,
        traffic_fit.SEED,
        *(s for s, _ in check.SPLITS.values()),
    ]
    assert len(set(seeds + [s + 1000 for s in seeds])) == len(seeds) * 2
    seed = check.SPLITS["validation"][0]
    ep, _, events, future = intraday.scenario(4, False, seed=seed, with_reference=True)
    other, _, shifted, ref = intraday.scenario(4, True, seed=seed, with_reference=True)
    assert ep == other and not np.array_equal(events.demand, future.demand)
    np.testing.assert_array_equal(events.demand, shifted.demand)
    np.testing.assert_array_equal(future.demand, ref.demand)
    np.testing.assert_array_equal(future.refunds[0], ref.refunds[0])


def test_likelihood_uses_censoring_and_includes_zero():
    means = np.array([0.3, 1.0, 12.0])
    p = np.exp(traffic_fit.likelihood([0, 1], 1, means))
    np.testing.assert_allclose(p[0], np.exp(-means))
    np.testing.assert_allclose(p[1], 1 - np.exp(-means))
    assert p[1, -1] > 0.99


def test_response_monotone_and_stable(model):
    t = adaptive.read(adaptive.DEFAULT, model, 1)
    for band in range(3):
        ratios = [t.correction(band, 5, count) for count in (0, 1, 5, 20, 1_000_000)]
        assert 0.5 <= ratios[0] < ratios[-1] <= 2
        assert ratios == sorted(ratios)
    assert t.correction(1, 10, 0) < 1 < t.correction(1, 10, 20)
    with pytest.raises(ValueError):
        t.correction(1, 0, 20)
    with pytest.raises(ValueError):
        replace(t, prior=np.full((3, 3), 0.2))


@pytest.mark.parametrize("slot", [1, 2])
def test_oracle_matches_ledger_per_rate(slot):
    ep, _, _, future = intraday.scenario(
        5, False, seed=traffic_fit.SEED, with_reference=True
    )
    supply = ep.supplies[0]
    lot = replace(supply.lot, stock=4)
    remaining = replace(ep, supplies=(replace(supply, lot=lot),))
    streams = replace(future, days=future.days[slot:], demand=future.demand[slot:])
    ledger = play(remaining, streams)
    best, revenue = check.reference(future, slot, lot.stock, int(lot.base))
    assert best == RATES[ledger.best]
    np.testing.assert_array_equal(revenue, ledger.revenue[:, 0])


def test_boundary_effective_price():
    values = np.zeros(len(RATES), dtype=int)
    assert check.score(5, 0, values, 100)["hits"] == 1
    assert check.score(0, 5, values, 100)["hits"] == 0
    assert check.score(45, 50, values, 100)["hits"] == 0


def test_observations_and_fast_plans_match_service(model):
    candidate = adaptive.read(adaptive.DEFAULT, model, 1)
    for i in range(5):
        ep, signal, events = intraday.scenario(i, True, seed=traffic_fit.SEED)
        lot = ep.supplies[0].lot
        start, methods = check.policies_for(ep, signal, model, {"new": candidate})
        before = intraday.replay(ep, signal, events, model)
        current = intraday.simulate(ep, events, start, methods)
        assert before == {k: current[k] for k in before}
        for hour in (13, 17):
            for sold in (0, 1, lot.stock - 1):
                sales = ((D(start) / 100, sold),) if sold else ()
                actual = live.recommend(
                    [replace(lot, stock=lot.stock - sold)],
                    signal,
                    live.Observations(ep.market.history, sales),
                    model,
                    hour,
                    traffic=candidate,
                )[0]
                assert actual.recommendation.saving * 100 == lot.base * methods["new"](
                    hour, lot.stock - sold, sales
                )


def test_sold_out_and_no_access_to_future():
    ep, _, events, future = intraday.scenario(6, False, with_reference=True)
    demand = np.zeros_like(events.demand)
    demand[0, 0, :] = ep.supplies[0].lot.stock
    demand[1, 1, :] = ep.supplies[0].lot.stock
    seen = []

    def record(hour, left, sales):
        seen.append((hour, left, sales))
        return 0

    first = check.checkpoints(
        ep, replace(events, demand=demand), future, 0, {"new": record}
    )
    assert first["13"]["new"]["decisions"] == TRIALS - 1
    assert first["17"]["new"]["decisions"] == TRIALS - 2
    prior = seen.copy()
    seen.clear()
    check.checkpoints(ep, replace(events, demand=demand), events, 0, {"new": record})
    assert seen == prior


def test_cannot_swap_validation_pick_or_prior(tmp_path):
    folder = tmp_path / "model"
    copytree(adaptive.DEFAULT, folder)
    file = folder / "validation.json"
    d = json.loads(file.read_text())
    d["selected_weight"] = 3 - d["selected_weight"]
    file.write_text(json.dumps(d))
    with pytest.raises(ValueError, match="выбор модели"):
        check.evaluate(folder, "test", 1)
    (folder / "calibration.json").write_text("{}")
    with pytest.raises(ValueError, match="калибровке"):
        check.evaluate(folder, "test", 1)


def test_bound_counts_whole_episodes_and_excludes_closed():
    from app.experiment import adaptive_bound

    records = adaptive_bound.audit_one(release.load(release.DEFAULT), 0)
    for group in records.values():
        assert group["17"]["decisions"] <= group["13"]["decisions"] <= TRIALS
        for row in group.values():
            assert row["perfect"] * adaptive_bound.REPEATS <= row["hits"]
            assert row["hits"] <= row["decisions"] * adaptive_bound.REPEATS
    summary = adaptive_bound.bound(
        {"decisions": 10000, "hits": 80000, "perfect": 0}, 500
    )
    assert summary["optimistic_pct"] == 50
    assert 50 < summary["upper_95_pct"] < 100


def test_adoption_rule_needs_financial_gain_and_no_accuracy_loss():
    report = {
        "day": {"new": {"gain_ci95_rub": ["0.01", "2.1"]}},
        "checkpoints": {
            "17": {"methods": {"new": {"hits": 5}, "feedback": {"hits": 5}}}
        },
    }
    assert check.eligible_for_default({"stable": report}, "new")
    report["day"]["new"]["gain_ci95_rub"][0] = "0"
    assert not check.eligible_for_default({"stable": report}, "new")
    report["day"]["new"]["gain_ci95_rub"][0] = "0.01"
    report["checkpoints"]["17"]["methods"]["new"]["hits"] = 4
    assert not check.eligible_for_default({"stable": report}, "new")
