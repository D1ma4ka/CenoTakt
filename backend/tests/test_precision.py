"""Сопоставимость данных и изоляция будущего при обучении календаря и отклика."""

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
    precision,
    precision_context,
    precision_world,
)
from app.experiment.ambiguity import hindsight_hits
from app.experiment.store_world import draw, play
from app.modules.pricing.demand import Observation

ROOT = Path(__file__).resolve().parents[2] / "models"


@pytest.fixture(scope="module")
def models():
    return precision.load(ROOT / "precision")


def test_splits_unchanged_future_and_counts():
    seeds = [s for s, _ in precision.SPLITS.values()]
    all_seeds = seeds + [s + 1000 for s in seeds]
    assert len(set(all_seeds)) == len(all_seeds)
    for old in (calibrated, observed_world):
        assert set(all_seeds).isdisjoint(s for s, _ in old.SPLITS.values())
    ep, panel, a = precision.sample("dev", 3)
    original, b = draw(precision.SPLITS["dev"][0], 3)
    assert ep == original and panel.store_days == 8 * 28
    np.testing.assert_array_equal(a.demand, b.demand)
    for first, second in zip(a.refunds, b.refunds, strict=True):
        np.testing.assert_array_equal(first, second)
    with pytest.raises(ValueError):
        precision.sample("dev", -1)
    with pytest.raises(ValueError):
        evaluate_calibrated.evaluate(ROOT, "diagnostic", None, variant="precision")


def test_calendar_learns_weekday_and_season():
    weekday = np.array([0.87, 0.94, 1, 0.98, 1.12, 1.15, 0.99])
    factor = (1 + 0.2 * precision_context.MONTH[:, None]) * weekday
    expected = np.full_like(factor, 1000)
    recovered = precision_context.fit_calendar(
        {"example": (expected * factor, expected)}
    )
    np.testing.assert_allclose(factor, recovered["example"])


def test_no_future_or_ineligible_history(models):
    ep, p, a = precision.sample("dev", 4)
    other, q, b = precision.sample("dev", 4, new_events=3)
    assert ep == other and not np.array_equal(a.demand, b.demand)
    np.testing.assert_array_equal(p.sales, q.sales)
    today = ep.supplies[0].lot.today
    excluded = (
        Observation(today, 900),
        Observation(today - panel_pricing.DAY, 800, sold_out=True),
        Observation(today - panel_pricing.DAY, 700, rate=Decimal("0.3")),
    )
    market = replace(other.market, history=other.market.history + excluded)
    old = precision.decisions(ep, p, models)
    new = precision.decisions(replace(other, market=market), q, models)
    for name in panel_models.NAMES:
        assert old[name][0] == new[name][0]
        np.testing.assert_array_equal(old[name][1], new[name][1])


def test_context_contract_and_integrity(models, tmp_path):
    ep, p, _ = precision.sample("dev", 7)
    for invalid in [None, replace(p, store_days=1400), replace(p, visitors_before=0)]:
        with pytest.raises(ValueError):
            precision.context(ep, invalid, models.calibration)
    assert np.isclose(np.exp(models.calibration.log_weights).sum(), 1)
    ctx = precision.context(ep, p, models.calibration)
    response = panel_pricing.curve(ctx)
    assert np.all(np.diff(response) >= 0)
    np.testing.assert_allclose(response[[0, 6, 10]], np.r_[1, 1 + ctx.lifts])
    folder = copytree(ROOT / "precision", tmp_path / "weights")
    path = folder / "context.json"
    path.write_text(path.read_text() + "\n")
    with pytest.raises(ValueError, match="контекст"):
        precision.load(folder)


def test_paired_score_and_revenue_guard(models):
    past = calibrated.load(ROOT / "calibrated")
    sizes = set()
    for i in range(20):
        ep, panel, streams = precision.sample("dev", i)
        if len(ep.supplies) in sizes:
            continue
        sizes.add(len(ep.supplies))
        ctx = precision.context(ep, panel, models.calibration)
        plans = panel_pricing.optimize(ctx, panel_pricing.curve(ctx))
        current = precision.decisions(ep, panel, models)
        assert current.keys() == set(panel_models.NAMES)
        guarded = plans.index(current["guarded"][0])
        assert plans.revenue[guarded] * 10000 >= plans.revenue.max() * (
            10000 - panel_models.GUARD_BP
        )
        rows = evaluate_calibrated.score(
            ep, panel, streams, past, models, variant="precision"
        )
        ledger = play(ep, streams)
        optimal = ledger.rates[ledger.best]
        for prefix, version in (
            ("old_", calibrated.decisions(ep, panel, past)),
            ("new_", current),
        ):
            for name, (rates, forecast) in version.items():
                assert np.all((0 <= forecast) & (forecast <= ctx.stocks))
                row = rows[prefix + name]
                assert row["profit"] == ledger.profit[ledger.index(rates)]
                assert row["exact"] <= row["hits"] <= row["lots"] == len(ep.supplies)
                assert row["hits"] == (20 * abs(optimal - rates) <= 100 - optimal).sum()
    assert sizes == {1, 2}


def test_optimistic_bound_holds_panel_fixed():
    # Нулевая ставка эталона разрешает отклонение на 5 п.п.
    np.testing.assert_array_equal(hindsight_hits([[0, 20], [5, 30], [5, 30]]), [3, 2])
    expected = []
    for j in range(precision_world.REPEATS):
        ep, _, future = precision.sample("diagnostic", 1, new_events=j)
        ledger = play(ep, future)
        expected.append(ledger.rates[ledger.best])
    _, counts = precision_world.replicate(1)
    assert counts == hindsight_hits(expected).tolist()
    result = precision_world.summarize([counts])
    assert result["lots"] == len(counts)
    assert 0 < result["optimistic_hit_pct"] <= result["hoeffding_upper_95_pct"] <= 100


def test_selections_and_manifest_lock(tmp_path):
    report = json.loads((ROOT / "precision" / "validation.json").read_text())
    totals = {
        ("all", k): {key: Decimal(v[key]) for key in ("hits", "profit", "cashback")}
        for k, v in report["scores"]["all"].items()
    }
    assert evaluate_calibrated.choose(totals) == report["selection"]
    assert evaluate_calibrated.choose(totals, "old_") == report["baseline_selection"]
    for folder in ("precision", "calibrated"):
        copytree(ROOT / folder, tmp_path / folder)
    changed = tmp_path / "precision" / "linear.json"
    changed.write_text(changed.read_text() + "\n")
    with pytest.raises(ValueError, match="После валидации"):
        evaluate_calibrated.evaluate(tmp_path, "stress", None, variant="precision")


def test_app_matches_selected_mlp_at_original_times():
    from app.modules.pricing import live, release
    from app.schemas.demand import DemandInput

    trained = precision.load(ROOT / "precision")
    deployed = release.load(release.DEFAULT)
    sizes = set()
    for i in range(32):
        ep, panel, _ = precision.sample("dev", i)
        if any(s.arrival != ep.supplies[0].lot.today for s in ep.supplies):
            continue
        lots = [s.lot for s in ep.supplies]
        sizes.add(len(lots))
        inputs = DemandInput(
            day=lots[0].today,
            history_through=lots[0].today - panel_pricing.DAY,
            store_days=panel.store_days,
            sales_0=panel.sales[0].tolist(),
            sales_30=panel.sales[1].tolist(),
            sales_50=panel.sales[2].tolist(),
            visitors_before=panel.visitors_before,
            visitors_reference=panel.visitors_reference,
        )
        expected, sales = precision.decisions(ep, panel, trained)["mlp"]
        result = live.recommend(
            lots, inputs, live.Observations(ep.market.history), deployed, ep.market.hour
        )
        for lot, r, rate, qty in zip(lots, result, expected, sales, strict=True):
            assert r.recommendation.saving * 100 == lot.base * rate
            assert abs(float(r.forecast["sales"]) - qty) <= 0.005001
    assert sizes == {1, 2}


def test_intraday_preserves_ledger_when_rates_are_unchanged(monkeypatch):
    from app.experiment import intraday
    from app.modules.pricing import live, release
    from app.modules.pricing.risk import Recommendation

    ep, signal, events = intraday.scenario(0, False)

    def fixed(lots, *args):
        lot = lots[0]
        price = lot.base * Decimal("0.70")
        rec = Recommendation(
            status="ok", price=price, saving=lot.base - price, reasons=[]
        )
        return [live.Advice(rec, {}, None)]

    monkeypatch.setattr(live, "recommend", fixed)
    rows = intraday.replay(ep, signal, events, release.load(release.DEFAULT))
    for k in ("stock", "feedback"):
        assert not rows[k]["changed"]
        assert rows[k] == rows["fixed"]


def test_retraining_cannot_overwrite_an_existing_release(tmp_path):
    from app.experiment.retrain_release import train

    previous = tmp_path / "weights"
    previous.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        train(tmp_path)
    assert previous.read_bytes() == b"existing"


def test_acceptance_balances_on_common_flows():
    from app.experiment.acceptance import compare_one
    from app.experiment.world import TRIALS
    from app.modules.pricing import release

    model = release.load(release.DEFAULT)
    a = compare_one(model, 0, False)
    b = compare_one(model, 0, True)
    assert a["base"] == b["base"] and a["discount15"] == b["discount15"]
    assert a["base"]["discount"] == a["base"]["cashback"] == 0
    assert a["discount15"]["cashback"] == 0
    for row in a.values():
        assert row["supplied"] == row["sold"] + row["waste"]
        assert row["supplied"] % TRIALS == 0
        assert row["profit"] + row["purchase"] + row["cashback"] == row["checkout"]
