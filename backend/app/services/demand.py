"""Подготовка входов MLP из журнала конкретного магазина без запросов по каждой партии."""

from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal as D

from sqlalchemy import select

from app.models.tables import DemandSignal, Movement
from app.modules.pricing import adaptive, live, release
from app.modules.pricing.demand import Observation
from app.modules.pricing.risk import blocked
from app.schemas.demand import DemandInput


def local_hour():
    return datetime.now().hour


def observations(product, rows, today):
    days = defaultdict(list)
    current = defaultdict(int)
    for row in rows:
        if row.day == today:
            if row.kind in {"sale", "cancel"} and row.base > 0:
                rate = D(row.cashback) / row.base
                current[rate] += row.quantity if row.kind == "sale" else -row.quantity
        elif row.day < today:
            days[row.day].append(row)
    history = []
    for day, entries in sorted(days.items()):
        available = {b.id for b in product.batches if b.made <= day <= b.expires}
        covered = {row.batch_id for row in entries if row.kind == "observed"}
        if not available or not available.issubset(covered):
            continue
        sales = [row for row in entries if row.kind in {"sale", "cancel"}]
        if any(row.cashback or row.batch_id not in available for row in sales):
            continue
        net = sum(
            row.quantity if row.kind == "sale" else -row.quantity for row in sales
        )
        if net >= 0:
            history.append(Observation(day, net))
    return live.Observations(tuple(history), tuple(current.items()))


def prepare(db, today, only=None):
    sid = db.info["store"]
    query = select(DemandSignal).where(DemandSignal.store_id == sid)
    if only is not None:
        query = query.where(DemandSignal.product_id == only.id)
    signals = {s.product_id: s for s in db.scalars(query)}
    if not signals:
        return None
    model = release.current()
    hour = local_hour()
    traffic = adaptive.current(model) if model is not None and 13 <= hour < 22 else None
    rows = defaultdict(list)
    query = select(
        Movement.gtin,
        Movement.day,
        Movement.batch_id,
        Movement.kind,
        Movement.base,
        Movement.cashback,
        Movement.quantity,
    ).where(
        Movement.store_id == sid,
        Movement.day.between(today - timedelta(days=14), today),
        Movement.kind.in_(("sale", "cancel", "observed")),
    )
    if only is not None:
        query = query.where(Movement.gtin == only.gtin)
    else:
        query = query.where(
            Movement.gtin.in_(
                select(DemandSignal.gtin).where(DemandSignal.store_id == sid)
            )
        )
    for row in db.execute(query):
        rows[row.gtin].append(row)

    def advise(product, evidence):
        active = sorted(
            (k for k, x in evidence.items() if not blocked(x)),
            key=lambda k: evidence[k].expires,
        )
        record = signals.get(product.id)
        if not record or (record.gtin, record.category) != (
            product.gtin,
            product.category,
        ):
            return {}, "Нет сопоставимых данных об акциях"
        if model is None:
            return {}, "Модель отключена или недоступна"
        lots = [evidence[k] for k in active]
        if not live.eligible(lots):
            return {}, "Параметры партий вне области применения MLP"
        try:
            signal = DemandInput.model_validate(record.payload)
            if signal.day != today:
                return {}, "Нужны свежие счётчики трафика"
            movements = rows[product.gtin]
            observed = observations(product, movements, today)
            # Учитывать только сопоставимый с экспериментом день одной партии.
            single = len(active) == 1 and not any(
                row.batch_id != active[0]
                and row.day == today
                and row.kind in {"sale", "cancel"}
                for row in movements
            )
            advice = live.recommend(
                lots, signal, observed, model, hour, traffic=traffic if single else None
            )
        except (ValueError, KeyError, ArithmeticError, IndexError):
            return {}, "Нет допустимого прогноза MLP для данных и ограничений плана"
        results = {}
        for k, item in zip(active, advice, strict=True):
            if record.source == "synthetic":
                item.recommendation.reasons.insert(
                    0, "Синтетические наблюдения демомагазина"
                )
            results[k] = (
                item.recommendation,
                {
                    "policy": item.policy,
                    "source": record.source,
                    "hour": hour,
                    "history_days": len(observed.history),
                    "sales_today": sum(q for _, q in observed.today)
                    if signal.track_from_open
                    else None,
                    "feedback": None
                    if item.feedback is None
                    else round(item.feedback, 4),
                },
                item.forecast,
            )
        return results, None

    return advise


def set_signal(db, product, data, today, previous):
    if data.day != today:
        raise ValueError("Счётчики нужны за текущий день магазина")
    payload = data.model_dump(mode="json")
    if (
        previous is not None
        and previous.source == "store"
        and previous.gtin == product.gtin
        and previous.category == product.category
        and previous.payload == payload
    ):
        return False
    row = previous or DemandSignal(store_id=db.info["store"], product_id=product.id)
    row.gtin, row.category = product.gtin, product.category
    row.source, row.payload = "store", payload
    db.add(row)
    return True
