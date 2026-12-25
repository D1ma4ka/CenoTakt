"""Экономика пересмотра ставки у одной партии в последний день продажи."""

import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from decimal import Decimal as D
from functools import cache
from pathlib import Path

import numpy as np

from app.experiment.observed_world import _observe
from app.experiment.panel_size import subset
from app.experiment.store_world import DAY, HOURS, _context, _events, play
from app.experiment.training import write_json
from app.experiment.world import RATES, TRIALS
from app.modules.pricing import live, release
from app.schemas.demand import DemandInput

SEED, COUNT = 124109, 500


def scenario(i, shift, *, seed=SEED, with_reference=False):
    ep, state, rng = _context(seed, i)
    supply = ep.supplies[0]
    lot = replace(supply.lot, expires=supply.lot.today)
    ep = replace(
        ep, supplies=(replace(supply, lot=lot),), market=replace(ep.market, hour=8)
    )
    full = _observe(state, np.random.default_rng([seed, i, 50001]), shift=shift)
    panel = subset(full, i, 8, seed=seed + 1000)
    signals = DemandInput(
        day=lot.today,
        history_through=lot.today - DAY,
        store_days=panel.store_days,
        sales_0=panel.sales[0].tolist(),
        sales_30=panel.sales[1].tolist(),
        sales_50=panel.sales[2].tolist(),
        visitors_before=panel.visitors_before,
        visitors_reference=panel.visitors_reference,
        track_from_open=True,
    )
    events = _events(ep, state, rng)
    if with_reference:
        independent = np.random.default_rng([seed, i, 50002])
        return ep, signals, events, _events(ep, state, independent)
    return ep, signals, events


def replay(ep, signal, events, model, *, ledger=None):
    lot = ep.supplies[0].lot

    @cache
    def rate(hour, left, sales):
        observed = live.Observations(ep.market.history, sales or ())
        config = (
            signal
            if sales is not None
            else signal.model_copy(update={"track_from_open": False})
        )
        item = live.recommend(
            [replace(lot, stock=left)], config, observed, model, hour
        )[0]
        return int(item.recommendation.saving * 100 / lot.base)

    initial = rate(8, lot.stock, ())
    return simulate(
        ep, events, initial, {"stock": rate, "feedback": rate}, ledger=ledger
    )


def simulate(ep, events, initial, policies, *, ledger=None):
    """Каждая стратегия ведёт собственные остатки на общих потоках дня."""
    lot = ep.supplies[0].lot
    if ledger is None:
        ledger = play(ep, events)
    idx = ledger.index((initial,))
    fixed = Counter(
        profit=int(ledger.profit[idx]),
        cashback=int(ledger.benefit[idx].sum()),
        waste=int((ledger.expired[idx] + ledger.returned[idx]).sum()),
    )
    result = {"fixed": fixed}
    for mode, decide in policies.items():
        totals = Counter()
        for trial in range(TRIALS):
            sold, net, cashback = 0, 0, 0
            sales = Counter()
            changed = False
            for period, hour in enumerate(HOURS):
                if sold == lot.stock:
                    break
                history = tuple(sorted(sales.items())) if mode != "stock" else None
                # Без обратной связи передаём отдельный флаг отсутствия покрытия.
                r = initial if period == 0 else decide(hour, lot.stock - sold, history)
                changed |= r != initial
                units = min(
                    lot.stock - sold, int(events.demand[period, trial, RATES.index(r)])
                )
                refunds = events.refunds[0][trial]
                returned = int(refunds[sold + units] - refunds[sold])
                sold += units
                net += units - returned
                cashback += (units - returned) * (int(lot.base) * r // 100)
                if units:
                    sales[D(r) / 100] += units
            totals.update(
                profit=net * int(lot.base) - cashback - lot.stock * int(lot.cost),
                cashback=cashback,
                waste=lot.stock - net,
                changed=int(changed),
            )
        result[mode] = totals
    return result


def compare(model, shift):
    totals = defaultdict(Counter)
    deltas = []
    for i in range(COUNT):
        ep, signal, events = scenario(i, shift)
        rows = replay(ep, signal, events, model)
        for key, row in rows.items():
            totals[key].update(row)
        deltas.append(rows["feedback"]["profit"] - rows["fixed"]["profit"])
    report = {
        k: {field: str(D(v) / TRIALS) for field, v in row.items() if field != "changed"}
        for k, row in totals.items()
    }
    for key in ("stock", "feedback"):
        report[key]["change_pct"] = round(
            100 * totals[key]["changed"] / (TRIALS * COUNT), 3
        )
    # Бутстрэп по целым эпизодам. Для денежных квантилей берём порядковые статистики.
    rng = np.random.default_rng(SEED + 2)
    gains = np.sort(rng.choice(deltas, (3000, COUNT)).sum(axis=1))
    report["gain_ci95_rub"] = [str(D(int(gains[i])) / TRIALS) for i in (75, 2924)]
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    model = release.load(release.DEFAULT)
    out = parser.parse_args().out
    result = {
        "synthetic": True,
        "version": model.version,
        "policy": live.POLICY,
        "seed": SEED,
        "episodes": COUNT,
        "trials": TRIALS,
        "hours": HOURS,
    }
    for label, shift in (("stable", False), ("shift", True)):
        result[label] = compare(model, shift)
        print(label, result[label], flush=True)
    write_json(out, result)
