"""Прогноз долей реализации по ставкам. Без доступа к скрытым параметрам."""

import json
import sys
from datetime import date, timedelta
from decimal import Decimal as D
from pathlib import Path

import numpy as np

from app.experiment.world import CATEGORIES, RATES, TRIALS, optimum, scenarios
from app.modules.pricing.engine import Plan, Rule, quote
from app.modules.pricing.risk import Evidence, recommend


def evidence(lot):
    today = date(2026, 1, 1)
    end = today + timedelta(days=lot.days)
    return Evidence(
        D(lot.base),
        D(lot.cost),
        end - timedelta(days=lot.life),
        end,
        today,
        lot.category,
        lot.stock,
        lot.sold,
        3 if lot.sold is not None else 0,
    )


def features(lot):
    sold = lot.sold
    ratio = (sold if sold is not None else 18) * (lot.days + 1) / (3 * lot.stock)
    return [
        1,
        min(2, ratio),
        lot.days / 12,
        lot.days / lot.life,
        lot.stock / 80,
        sold is None,
        *[lot.category == cat for cat in CATEGORIES],
    ]


def train(dev):
    x = np.array([features(lot) for lot, _ in dev])
    y = np.array([np.array(units) / (TRIALS * lot.stock) for lot, units in dev])
    rng = np.random.default_rng(411)
    w = rng.normal(0, 0.3, (x.shape[1], 24))
    v = rng.normal(0, 0.3, (24, len(RATES)))
    for _ in range(150):
        for ids in np.array_split(rng.permutation(len(dev)), 30):
            h = np.tanh(x[ids] @ w)
            error = (h @ v - y[ids]) / len(ids)
            w -= 0.04 * x[ids].T @ ((error @ v.T) * (1 - h * h))
            v -= 0.04 * h.T @ error
    return lambda lot: np.clip(np.tanh(features(lot) @ w) @ v, 0, 1)


def candidate(lot, strength):
    saving = recommend(evidence(lot), strength).saving
    return None if saving is None else int(saving * 20 / lot.base)


def hit(index, best):
    # Пропуск ставки на доступной партии всегда считается промахом.
    return index is not None and abs(index - best) * 20 <= 20 - best


def run(final):
    dev = list(scenarios("dev"))
    net = train(dev)
    group = list(scenarios("test" if final else "validation"))
    if not final:
        for strength in [80, 90, 100, 110, 120]:
            print(
                strength,
                sum(hit(candidate(l, strength), optimum(l, u)) for l, u in group),
            )
        return
    results = {}
    examples = {}
    for lot, units in group:
        best = optimum(lot, units)
        rates = {
            "base": 0,
            "risk": candidate(lot, 90),
            "network": int(np.argmax(net(lot) * (100 - np.array(RATES)))),
        }
        for name in ("step", "linear"):
            q = quote(D(lot.base), lot.days, Plan(rules=[Rule(model=name)]))
            rates[name] = min(
                range(len(RATES)),
                key=lambda i: abs(lot.base * RATES[i] - q.saving * 100),
            )

        def price(i, base=lot.base):
            return base * (100 - RATES[i]) // 100

        label = "0–1" if lot.days < 2 else "2–4" if lot.days < 5 else "5+"
        for scope in ["all", lot.category, label]:
            section = results.setdefault(scope, {})
            for name, j in {**rates, "oracle": best}.items():
                row = section.setdefault(
                    name,
                    {
                        "n": 0,
                        "hits": 0,
                        "absolute": 0,
                        "loss": 0,
                        "waste": 0,
                        "cash": 0,
                        "nonzero": 0,
                        "missing_history": 0,
                    },
                )
                row["hits"] += hit(j, best)
                if j is None:
                    row["missing"] = row.get("missing", 0) + 1
                    j = 0  # Цена без акции для MAE, экономики и списаний.
                diff = abs(price(j) - price(best))
                row["n"] += 1
                row["absolute"] += diff
                row["loss"] += price(best) * units[best] - price(j) * units[j]
                row["waste"] += lot.stock * TRIALS - units[j]
                row["cash"] += (lot.base - price(j)) * units[j]
                row["nonzero"] += j > 0
                row["missing_history"] += lot.sold is None
        index = rates["risk"] or 0
        kind = (
            "no_recommendation"
            if rates["risk"] is None
            else "missing"
            if lot.sold is None
            else "miss"
            if index != best
            else "hit"
            if best
            else "base"
        )
        examples.setdefault(
            kind,
            dict(
                vars(lot),
                price=price(index),
                oracle=price(best),
                loss=(price(best) * units[best] - price(index) * units[index]) / TRIALS,
            ),
        )
    for section in results.values():
        for row in section.values():
            row["mae"] = round(row.pop("absolute") / row["n"], 3)
            row["percent"] = round(row["hits"] * 100 / row["n"], 3)
            for k in ("loss", "waste", "cash"):
                row[k] = row[k] / TRIALS
    out = Path("../docs/p3/backend/results.json")
    out.write_text(
        json.dumps(
            {"scores": results, "examples": examples}, ensure_ascii=False, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
    print(results["all"], examples)


if __name__ == "__main__":
    run("--final" in sys.argv)
