"""Проверки протокола P3 на малых примерах без обучения и подбора параметров."""

from itertools import islice

from app.experiment.world import RATES, SPLITS, TRIALS, Lot, optimum, scenarios


def test_p3_oracle_prefers_lower_cashback_on_tie():
    lot = Lot("tie", "Хлеб", 100, 60, 10, 0, 7, 3)
    # 380 × 100 = 400 × 95. Дальнейший кэшбэк уже не увеличит продажи.
    units = [380] + [400] * (len(RATES) - 1)
    assert optimum(lot, units) == 0
    units[0] -= 1
    assert optimum(lot, units) == 1


def test_p3_synthetic_samples_are_repeatable_and_stock_limited():
    assert RATES == tuple(range(0, 51, 5))
    assert TRIALS == 40
    assert SPLITS == {"dev": (137, 2400), "validation": (271, 600), "test": (593, 1200)}
    for split in SPLITS:
        sample = list(islice(scenarios(split), 3))
        assert sample == list(islice(scenarios(split), 3))
        assert len(sample) == 3
        for lot, units in sample:
            assert len(units) == len(RATES)
            assert sorted(units) == units
            assert 0 <= units[0] <= units[-1] <= lot.stock * TRIALS


def test_p3_missing_is_a_miss_even_at_zero_optimum(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace

    import numpy as np

    from app.experiment import evaluate

    lot = Lot("missing", "Хлеб", 100, 60, 10, 0, 7, 3)
    units = [300] * len(RATES)
    monkeypatch.setattr(evaluate, "scenarios", lambda split: [(lot, units)])
    monkeypatch.setattr(evaluate, "train", lambda data: lambda lot: np.ones(len(RATES)))
    monkeypatch.setattr(
        evaluate, "recommend", lambda *args: SimpleNamespace(saving=None)
    )
    folder = tmp_path / "backend"
    folder.mkdir()
    target = tmp_path / "docs/p3/backend/results.json"
    target.parent.mkdir(parents=True)
    monkeypatch.chdir(folder)
    evaluate.run(final=True)
    scores = json.loads(target.read_text())["scores"]["all"]
    risk = scores["risk"]
    assert risk["n"] == risk["missing"] == 1
    assert risk["hits"] == 0 and scores["base"]["hits"] == 1
    for field in ("mae", "loss", "waste", "cash"):
        assert risk[field] == scores["base"][field]
