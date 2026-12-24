"""Парное сравнение стратегий. Из backend: python -m app.experiment.store --help."""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from decimal import Decimal as D
from itertools import batched

from app.experiment.store_world import SPLITS, VERSION, Episode, generate, play
from app.experiment.world import RATES, TRIALS
from app.modules.pricing import risk, risk_v2

FIXED = 15
STRATEGIES = ("base", "fixed", risk.VERSION, risk_v2.VERSION, "oracle")


def policies(episode: Episode):
    """Нет доступа к потокам, вероятностям возврата или будущему режиму."""
    old = []
    for supply in episode.supplies:
        lot = supply.lot
        # У плановой поставки известен день поступления, новых продаж ещё нет.
        old.append(risk.recommend(replace(lot, today=supply.arrival or lot.today)))
    new = risk_v2.optimize(episode.supplies, episode.market)
    return {risk.VERSION: old, risk_v2.VERSION: [d.recommendation for d in new]}, new


def _rate(rec, base):
    if rec.price is None:
        return 0
    rate = (base - rec.price) * 100 / base
    if rate not in RATES:
        raise ValueError("Цена вне сетки эксперимента")
    return int(rate)


def score(episode, ledger, recommendations, decisions, *, plans=None):
    n = len(episode.supplies)
    base = int(episode.supplies[0].lot.base)
    stock = sum(s.lot.stock for s in episode.supplies)
    indices = {"base": 0, "fixed": ledger.index([FIXED] * n), "oracle": ledger.best}
    for model, records in recommendations.items():
        indices[model] = ledger.index([_rate(rec, base) for rec in records])
    for model, rates in (plans or {}).items():
        if model in indices or len(rates) != n:
            raise ValueError("Некорректный дополнительный план")
        indices[model] = ledger.index(rates)
    rows = {}
    optimal = ledger.rates[ledger.best]
    for name in (*STRATEGIES, *(plans or {})):
        idx = indices[name]
        selected = ledger.rates[idx]
        missing = [False] * n
        if name in recommendations:
            missing = [rec.price is None for rec in recommendations[name]]
        benefit = int(ledger.benefit[idx].sum())
        cashback = 0 if name == "fixed" else benefit
        gross = int(ledger.gross[idx].sum())
        returned = int(ledger.returned[idx].sum())
        expired = int(ledger.expired[idx].sum())
        diff = abs(selected - optimal) * base // 100
        hit = diff * 20 <= (100 - optimal) * base // 100
        row = Counter(
            episodes=1,
            lots=n,
            hits=sum(
                int(ok and not absent) for ok, absent in zip(hit, missing, strict=True)
            ),
            missing=sum(missing),
            unnecessary=int(((selected > 0) & (optimal == 0)).sum()),
            price_error=int(diff.sum()),
            supplied=stock * TRIALS,
            purchase=sum(int(s.lot.cost) * s.lot.stock for s in episode.supplies)
            * TRIALS,
            gross=gross,
            returned=returned,
            sold=gross - returned,
            expired=expired,
            waste=expired + returned,
            checkout=int(ledger.revenue[idx].sum()) + cashback,
            cashback=cashback,
            discount=benefit - cashback,
            profit=int(ledger.profit[idx]),
            loss=int(ledger.profit[ledger.best] - ledger.profit[idx]),
        )
        if name == risk_v2.VERSION:
            for j, decision in enumerate(decisions):
                if decision.forecast is not None:
                    # Округление ошибки до миллионной штуки даёт точное сложение блоков.
                    row["forecasts"] += 1
                    # Средняя квадратичная ошибка вероятности события по каждому потоку.
                    probability = decision.forecast.expiry_probability
                    events = int(ledger.expiry_events[idx, j])
                    row["brier"] += round(
                        1_000_000
                        * (
                            events * (1 - probability) ** 2
                            + (TRIALS - events) * probability**2
                        )
                        / TRIALS
                    )
                    actual = D(int(ledger.gross[idx, j])) / TRIALS
                    row["sales_error"] += round(
                        abs(decision.forecast.sales - actual) * 1_000_000
                    )
        rows[name] = row
    return rows


def _sample(episode, ledger, policies_by_name, decisions):
    def prediction(forecast):
        return (
            {k: str(round(v, 3)) for k, v in asdict(forecast).items()}
            if forecast
            else None
        )

    lots = []
    selected = ledger.index(
        [
            _rate(d.recommendation, s.lot.base)
            for d, s in zip(decisions, episode.supplies, strict=True)
        ]
    )
    for j, (supply, decision) in enumerate(
        zip(episode.supplies, decisions, strict=True)
    ):
        lots.append(
            {
                "arrival": str(supply.arrival),
                "expires": str(supply.lot.expires),
                "stock": supply.lot.stock,
                "base": str(supply.lot.base),
                "cost": str(supply.lot.cost),
                "risk_1_price": str(policies_by_name[risk.VERSION][j].price),
                "recommendation": decision.recommendation.model_dump(mode="json"),
                "forecast": prediction(decision.forecast),
                "simulated_sales": str(D(int(ledger.gross[selected, j])) / TRIALS),
                "simulated_profit": str(
                    D(int(ledger.revenue[selected, j])) / TRIALS
                    - supply.lot.cost * supply.lot.stock
                ),
                "reference": prediction(decision.reference),
                "oracle_rate_percent": int(ledger.rates[ledger.best, j]),
            }
        )
    return {
        "category": episode.supplies[0].lot.category,
        "day": str(episode.supplies[0].lot.today),
        "hour": episode.market.hour,
        "history_days": len(episode.market.history),
        "lots": lots,
    }


def _block(task):
    split, start, stop, example = task
    totals = defaultdict(Counter)
    sample = None
    for index in range(start, stop):
        episode, streams = generate(split, index)
        chosen, decisions = policies(episode)
        ledger = play(episode, streams)
        scores = score(episode, ledger, chosen, decisions)
        scopes = (
            "all",
            "short_history" if len(episode.market.history) < 3 else "history",
            "competing" if len(episode.supplies) > 1 else "single",
            streams.regime,
        )
        for scope in scopes:
            for model, row in scores.items():
                totals[scope, model].update(row)
        if index == example:
            sample = _sample(episode, ledger, chosen, decisions)
    return dict(totals), sample


def _report(row):
    def mean(value, denominator):
        return format(D(value) / denominator, ".3f")

    result = {k: row[k] for k in ("episodes", "lots", "hits", "missing", "unnecessary")}
    result["hit_percent"] = mean(row["hits"] * 100, row["lots"])
    result["price_mae_rub"] = mean(row["price_error"], row["lots"])
    if row["forecasts"]:
        result["forecasts"] = row["forecasts"]
        result["expiry_brier"] = mean(row["brier"], row["forecasts"] * 1_000_000)
        result["sales_mae_units"] = mean(
            row["sales_error"], row["forecasts"] * 1_000_000
        )
    for k in (
        "supplied",
        "purchase",
        "gross",
        "returned",
        "sold",
        "expired",
        "waste",
        "checkout",
        "cashback",
        "discount",
        "profit",
        "loss",
    ):
        result[k] = mean(row[k], TRIALS)
    return result


def compare(split="dev", start=0, count=100, workers=1, example=None):
    if split not in SPLITS or start < 0 or count < 1 or workers < 1:
        raise ValueError("Проверьте выборку, номер, число эпизодов и процессов")
    if example is not None and not start <= example < start + count:
        raise ValueError("Пример должен быть в выбранном диапазоне")
    blocks = (
        (split, k, min(k + 32, start + count), example)
        for k in range(start, start + count, 32)
    )
    totals = defaultdict(Counter)
    sample = None

    def merge(results):
        nonlocal sample
        for rows, selected in results:
            sample = selected or sample
            for key, row in rows.items():
                totals[key].update(row)

    if workers == 1:
        merge(map(_block, blocks))
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for batch in batched(blocks, 2 * workers):
                merge(pool.map(_block, batch))

    scores = defaultdict(dict)
    for (scope, model), row in totals.items():
        scores[scope][model] = _report(row)
    result = {
        "generator": VERSION,
        "synthetic": True,
        "split": split,
        "seed": SPLITS[split],
        "start": start,
        "count": count,
        "trials": TRIALS,
        "rates_percent": RATES,
        "fixed_discount_percent": FIXED,
        "scores": dict(scores),
    }
    if sample:
        result["example"] = {"index": example, **sample}
    return result


def summary(result):
    print(f"CenoTakt · синтетический опыт {result['generator']} · {result['split']}")
    print(
        f"Эпизодов {result['count']}, партий {result['scores']['all']['base']['lots']}, потоков на эпизод {TRIALS}"
    )
    print(
        "Стратегия       Прибыль, ₽   Списано, шт.    Кэшбэк, ₽    Скидка, ₽   В допуске"
    )
    for name, row in result["scores"]["all"].items():
        print(
            f"{name:<12}{row['profit']:>14}{row['waste']:>15}{row['cashback']:>13}{row['discount']:>13}{row['hit_percent']:>11}%"
        )
    print("base — без акции, fixed — скидка на кассе 15%, oracle — эталон.")
    if "example" in result:
        sample = result["example"]
        print(
            f"\nЭпизод {sample['index']} · {sample['category']} · {sample['day']} в {sample['hour']}:00"
        )
        for i, lot in enumerate(sample["lots"], 1):
            rec = lot["recommendation"]
            print(
                f"Партия {i} · на кассе {lot['base']} ₽ · кэшбэк {rec['saving']} ₽ · после выплаты {rec['price']} ₽"
            )
            print("  " + "\n  ".join(rec["reasons"]))
            print(
                f"  Среднее по потокам симулятора — продажи {lot['simulated_sales']} шт., прибыль {lot['simulated_profit']} ₽"
            )


def main():
    parser = argparse.ArgumentParser(
        description="Сравнение на синтетических эпизодах магазина"
    )
    parser.add_argument("--split", choices=SPLITS, default="dev")
    parser.add_argument("--start", type=int, default=0, help="Первый номер эпизода")
    parser.add_argument("--count", type=int, default=100, help="Число эпизодов")
    parser.add_argument(
        "--workers", type=int, default=1, help="Число локальных процессов"
    )
    parser.add_argument(
        "--example", type=int, help="Дополнительно показать план для этого номера"
    )
    parser.add_argument(
        "--summary", action="store_true", help="Вывести таблицу вместо JSON"
    )
    args = vars(parser.parse_args())
    compact = args.pop("summary")
    try:
        result = compare(**args)
    except ValueError as exc:
        parser.error(str(exc))
    if compact:
        summary(result)
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
