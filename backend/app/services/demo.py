from datetime import date, datetime, timedelta
from decimal import Decimal as D
from random import Random

from sqlalchemy import delete, select

from app.models.tables import Batch, History, Link, Log, Movement, Product, Saved, State
from app.modules.analytics.metrics import active, totals
from app.modules.datamatrix.parser import check_digit
from app.modules.pricing.engine import Experiment, Plan, Rule, quote
from app.services.advice import snapshot_advice

GROUPS = [
    (
        "Молочные продукты",
        "Белый луг",
        89,
        "Молоко 3,2% · 1 л|Кефир 1% · 900 мл|Йогурт клубника|Сметана 20%|Творог 5% · 200 г|Ряженка 4%|Сыр сливочный|Масло 82%|Сливки 10%|Простокваша",
    ),
    (
        "Выпечка",
        "Тёплый хлеб",
        55,
        "Круассан сливочный|Хлеб ржаной|Багет французский|Булочка с маком|Чиабатта|Батон нарезной|Кекс лимонный|Пирог с яблоком|Хлеб злаковый|Слойка с вишней",
    ),
    (
        "Овощи",
        "Зелёный склон",
        110,
        "Томаты черри|Огурцы короткие|Кабачки|Перец сладкий|Морковь мытая|Картофель молодой|Редис|Салат айсберг|Брокколи|Шпинат",
    ),
    (
        "Фрукты",
        "Южный сад",
        165,
        "Яблоки Гала|Груши|Виноград белый|Мандарины|Бананы|Сливы|Авокадо|Апельсины|Киви|Лимоны",
    ),
    (
        "Готовая еда",
        "Своя кухня",
        220,
        "Салат Цезарь|Паста с грибами|Сэндвич с сыром|Борщ|Ролл с курицей|Плов|Суп тыквенный|Сырники|Лазанья|Каша овсяная",
    ),
    (
        "Напитки",
        "Капля",
        95,
        "Сок яблочный|Морс клюквенный|Квас хлебный|Смузи манго|Лимонад|Сок апельсиновый|Холодный чай|Какао|Компот|Коктейль ванильный",
    ),
]


def snapshot(db, day, values):
    sid = db.info["store"]
    row = db.get(History, (sid, day)) or History(store_id=sid, day=day)
    for k, v in values.items():
        setattr(row, k, int(v * 100) if isinstance(v, D) else v)
    db.add(row)


def history(db):
    return [
        {
            "day": h.day,
            "price": D(h.price) / 100,
            "base": D(h.base) / 100,
            "batches": h.batches,
            "expiring": h.expiring,
            "savings": D(h.savings) / 100,
            "avoided": D(h.avoided) / 100,
        }
        for h in db.scalars(
            select(History)
            .where(History.store_id == db.info["store"])
            .order_by(History.day.desc())
            .limit(30)
        ).all()[::-1]
    ]


def seed(db, today: date, *, expanded=False):
    from sqlalchemy import select

    from app.models.tables import DemandSignal, Receipt, Shop

    if db.info.get("store", 1) != 1:
        raise ValueError("Только для демомагазина")
    db.info["store"] = 1
    if not db.get(Shop, 1):
        db.add(Shop(id=1, name="Демомагазин", address="Локальный пример", slug="demo"))
        db.flush()
    rng = Random(1701)
    plan = Plan()
    for table in (Receipt, Movement, Link, Log, History, Saved, DemandSignal):
        db.execute(delete(table).where(table.store_id == 1))
    db.execute(
        delete(Batch).where(
            Batch.product_id.in_(select(Product.id).where(Product.store_id == 1))
        )
    )
    db.execute(delete(Product).where(Product.store_id == 1))
    db.execute(delete(State).where(State.id == 1))
    db.add(
        State(
            id=1,
            pricing_mode="auto" if expanded else "rules",
            plan=plan.model_dump(mode="json"),
        )
    )
    for i in range(60):
        category, producer, start, names = GROUPS[i % 6]
        body = f"02000000{i + 1:05d}"
        p = Product(
            store_id=1,
            name=names.split("|")[i // 6],
            producer=producer,
            category=category,
            gtin=body + check_digit(body),
        )
        for j in range(2):
            days = (i if i < 4 else rng.randint(1, 10)) if not j else rng.randint(5, 16)
            if i == 54 and not j:
                days = -1
            base = (start + rng.randint(-12, 64) + j * 3) * 100 + 90
            p.batches.append(
                Batch(
                    made=today - timedelta(days=rng.randint(1, 4)),
                    expires=today + timedelta(days=days),
                    base=base,
                    cost=base * 66 // 100,
                    quantity=rng.randint(4, 58),
                )
            )
        db.add(p)
    # Отдельные синтетические корзины предыдущих дней.
    for offset in range(29, 0, -1):
        basket = []
        shift = rng.randint(-9, 8)
        for _ in range(rng.randint(96, 122)):
            base = D(rng.randint(60, 225) + shift)
            days = rng.randint(0, 14)
            basket.append(
                {
                    "base": base,
                    "cost": base * D(".66"),
                    "days": days,
                    "quantity": rng.randint(5, 60),
                    "offer": quote(base, days, plan),
                }
            )
        snapshot(db, today - timedelta(days=offset), totals(basket))
    for model, name in [
        ("linear", "Мягкое снижение"),
        ("step", "Последние четыре дня"),
    ]:
        x = Experiment(
            plan=Plan(rules=[Rule(model=model)]),
            base=149,
            cost=90,
            quantity=50,
            days=10,
        )
        db.add(Saved(store_id=1, name=name, experiment=x.model_dump(mode="json")))
    for i, message in enumerate(
        [
            "Загружен демокаталог",
            "Созданы сценарии расчёта",
            "Применена ступенчатая модель",
            "Обновлены цены партий",
        ]
    ):
        db.add(
            Log(
                store_id=1,
                message=message,
                at=datetime.now() - timedelta(seconds=3 - i),
            )
        )
    from app.services.movements import initialize

    initialize(db, today, GROUPS)
    if expanded:
        from app.services.assortment import extend

        extend(db, today)
    from app.services.offers import catalog

    items = catalog(db, plan, today)
    snapshot(db, today, totals(active(items)))
    snapshot_advice(db, items)
    db.commit()
