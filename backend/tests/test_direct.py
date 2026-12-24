"""Независимость будущего, допуск цены, ограничения выплат и загрузка весов."""

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("catboost", exc_type=ModuleNotFoundError)
pytest.importorskip("sklearn", exc_type=ModuleNotFoundError)

from app.experiment import ambiguity, cashback, direct, evaluate_direct, train_direct
from app.experiment.store_world import SPLITS, draw, generate, play
from app.experiment.world import RATES
from app.modules.pricing.risk_v2 import optimize

MODELS = Path(__file__).resolve().parents[2] / "models"


def test_first_continuation_keeps_history_and_previous_seeds():
    old = set(SPLITS.values()) | {s for s, _ in cashback.SAMPLES.values()}
    new = [seed for seed, _ in direct.SPLITS.values()] + [ambiguity.SEED]
    assert len(set(new)) == len(new) and not old.intersection(new)
    ep, s = generate("dev", 1)
    other, f = draw(SPLITS["dev"], 1, continuation=1)
    assert ep == other and not np.array_equal(s.demand, f.demand)
    np.testing.assert_array_equal(direct.features(ep), direct.features(other))
    assert direct.features(ep).shape == (2, len(direct.FEATURES))
    with pytest.raises(ValueError):
        draw(SPLITS["dev"], 1, continuation=-1)


def test_tolerance_is_relative_to_effective_price():
    # 5% кэшбэка в допуске для 0%, но 25% за его пределами для 20%.
    assert ambiguity.hindsight_hits([[0, 20], [5, 25]]).tolist() == [2, 1]
    result = ambiguity.summarize([[20, 10], [15]])
    assert result["optimistic_hit_pct"] == 75 and result["perfect_lots"] == 1


def test_reject_out_of_scope():
    ep, _ = generate("dev", 0)
    first = ep.supplies[0]
    for lot in (
        replace(first.lot, cap=Decimal(25)),
        replace(first.lot, stock=0),
        replace(first.lot, conflict=True),
    ):
        with pytest.raises(ValueError):
            direct.features(replace(ep, supplies=(replace(first, lot=lot),)))


def test_guard_uses_joint_plan_and_rejects_high_expected_loss():
    ep, _ = generate("dev", 1)
    decisions = optimize(ep.supplies, ep.market)
    fallback = train_direct.reference(ep, decisions)
    assert train_direct.cost_of_change(ep, decisions, fallback) == 0
    proposal = (50, 50)
    assert train_direct.cost_of_change(ep, decisions, proposal) > 50
    assert train_direct.constrained(ep, decisions, proposal, 50) == fallback


def test_predictions_and_scoring_on_dev():
    models, limit = train_direct.load(MODELS / "direct")
    original = cashback.load_all(MODELS / "v3" / "cashback")
    for i in [0, 1, 2, 4]:
        ep, s = generate("dev", i)
        proposals = train_direct.recommend(ep, models, limit)
        scores = evaluate_direct.assess(ep, s, original, models, limit)
        ledger = play(ep, s)
        for key, rates in proposals.items():
            assert len(rates) == len(ep.supplies) and set(rates) <= set(RATES)
            assert train_direct._metrics(ledger, rates)["hits"] == scores[key]["hits"]
            assert scores[key]["profit"] == ledger.profit[ledger.index(rates)]
            assert 0 <= scores[key]["exact"] <= scores[key]["hits"] <= len(ep.supplies)


def test_bootstrap_groups_lots_and_preserves_sign():
    ci = evaluate_direct.paired_interval([[2, 1, -40]] * 4)
    assert ci["hits_ci95_pp"] == [50, 50]
    assert ci["profit_ci95_rub"] == ["-4", "-4"]
