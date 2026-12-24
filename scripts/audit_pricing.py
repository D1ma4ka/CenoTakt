"""Повтор P3 без перезаписи отчёта. Входы и эталон только из старого опыта."""

import hashlib
import json
from collections import Counter
from contextlib import chdir, redirect_stdout
from decimal import Decimal as D
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from app.experiment import evaluate
from app.experiment.world import RATES, SPLITS, TRIALS, optimum, scenarios
from app.modules.pricing.risk import VERSION, recommend

ROOT = Path(__file__).resolve().parents[1]
REPORT = Path("docs/p3/backend/results.json")


def replay():
    # evaluate.run в версии P3 пишет по фиксированному пути относительно backend.
    with TemporaryDirectory() as folder:
        work = Path(folder) / "backend"
        work.mkdir()
        target = Path(folder) / REPORT
        target.parent.mkdir(parents=True)
        with chdir(work), redirect_stdout(StringIO()):
            evaluate.run(final=True)
        raw = target.read_bytes()
    if raw != (ROOT / REPORT).read_bytes():
        raise ValueError("Результат P3 изменился. Проверьте код, зависимости и данные")
    scores = json.loads(raw, parse_float=D)["scores"]["all"]
    return hashlib.sha256(raw).hexdigest(), scores


def audit(scores):
    """Проверяем рекомендацию с настройками сервиса и считаем прибыль независимо."""
    groups = {name: Counter() for name in ("ok", "fallback")}
    stock = purchase = best_profit = risk_profit = cash = sales = 0
    for lot, units in scenarios("test"):
        rec = recommend(evaluate.evidence(lot))
        expected = "fallback" if lot.sold is None else "ok"
        if rec.status != expected:
            raise ValueError(f"{lot.key}: статус {rec.status} вместо {expected}")
        if (
            rec.price is None
            or rec.saving is None
            or rec.price + rec.saving != lot.base
        ):
            raise ValueError(f"{lot.key}: нет корректной цены")
        prices = [D(lot.base) * (100 - rate) / 100 for rate in RATES]
        choice = prices.index(rec.price)
        best = optimum(lot, units)
        stock += lot.stock
        cost = lot.stock * lot.cost
        purchase += cost
        # До деления на TRIALS все суммы и объёмы накоплены по всем потокам.
        best_profit += prices[best] * units[best] - cost * TRIALS
        risk_profit += rec.price * units[choice] - cost * TRIALS
        cash += rec.saving * units[choice]
        sales += units[choice]
        row = groups[rec.status]
        error = abs(rec.price - prices[best])
        row["n"] += 1
        row["hits"] += error * 20 <= prices[best]
        row["exact"] += choice == best
        row["above_optimal_rate"] += choice > best
        row["below_optimal_rate"] += choice < best
        row["zero_optimum"] += best == 0
        row["cashback_at_zero_optimum"] += best == 0 and choice > 0
        row["zero_at_positive_optimum"] += best > 0 and choice == 0
        row["absolute_error_rub"] += error
        row["loss_rub"] += (
            prices[best] * units[best] - rec.price * units[choice]
        ) / TRIALS

    total = groups["ok"] + groups["fallback"]
    checks = {
        "n": total["n"],
        "hits": total["hits"],
        "missing_history": groups["fallback"]["n"],
        "loss": (best_profit - risk_profit) / TRIALS,
        "waste": stock - D(sales) / TRIALS,
        "cash": cash / TRIALS,
        "mae": round(total["absolute_error_rub"] / total["n"], 3),
    }
    for key, value in checks.items():
        if value != scores["risk"][key]:
            raise ValueError(f"Расхождение с P3 по {key}: {value}")
    for row in scores.values():
        row["profit_rub"] = best_profit / TRIALS - row["loss"]
        row["sales_units"] = stock - row["waste"]
    return {
        "stock_units": stock,
        "purchase_rub": purchase,
        "scores": scores,
        "risk_by_history": groups,
    }


if __name__ == "__main__":
    digest, scores = replay()
    report = {
        "model": VERSION,
        "source": "P3 synthetic replay",
        "results_sha256": digest,
        "splits_seed_size": SPLITS,
        "trials_per_lot": TRIALS,
        "rates_percent": RATES,
        **audit(scores),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
