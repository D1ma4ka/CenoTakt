from decimal import Decimal as D

import pytest

from app.modules.pricing.engine import Experiment, Plan, Rule, quote, simulate


@pytest.mark.parametrize(
    "model,days,price",
    [
        ("fixed", 5, 89),
        ("percent", 5, 85),
        ("step", 5, 100),
        ("step", 4, 85),
        ("step", 2, 65),
        ("step", 0, 65),
        ("linear", 7, 100),
        ("linear", 0, 60),
    ],
)
def test_rules(model, days, price):
    assert quote(D(100), days, Plan(rules=[Rule(model=model)])).price == price


def test_constraints():
    plan = Plan(rules=[Rule(model="fixed"), Rule(model="percent")])
    assert quote(D(100), 0, plan).price == D("75.65")
    plan.rules.reverse()
    assert quote(D(100), 0, plan).price == 89
    plan.rules[1].enabled = False
    assert quote(D(100), 0, plan).price == 85
    assert quote(D("10.10"), 0, plan).price == D("8.59")
    assert quote(D(100), 0, Plan(floor=78)).price == 78
    assert quote(D(100), 7, Plan(ceiling=96)).price == 96
    assert quote(D("1.01"), 0, Plan(cap=10)).price == D(".91")
    with pytest.raises(ValueError):
        quote(D(100), -1, plan)
    with pytest.raises(ValueError):
        quote(D(100), 4, Plan(cap=0, ceiling=50))


@pytest.mark.parametrize(
    "changes",
    [
        {"days": -1},
        {"days": 366},
        {"quantity": 0},
        {"base": "1.001"},
        {"cost": 0},
        {"sold": 101},
        {"plan": {"rules": [{"model": "bad"}]}},
        {"plan": {"rules": [{"model": "linear", "params": {"window": 0}}]}},
    ],
)
def test_validation(changes):
    values = {"base": 100, "cost": 50, "quantity": 10, "days": 1, "plan": {}}
    with pytest.raises(ValueError):
        Experiment(**(values | changes))


def test_simulation():
    result = simulate(
        Experiment(
            base=100, cost=50, days=0, plan={}, quantity=10, sold=80, baseline=50
        )
    )
    assert len(result["series"]) == 1
    assert (
        result["margin"] == 20 and result["original"] == 0 and result["avoided"] == 150
    )


def test_extension(monkeypatch):
    from app.modules.pricing.engine import MODELS, Model, Parameter, metadata

    model = Model(
        "amount",
        "Сумма",
        "Тестовый вычет",
        {"amount": Parameter("Сумма", D(7), D(0), D(10))},
        lambda price, days, p: price - p["amount"],
    )
    monkeypatch.setitem(MODELS, model.id, model)
    assert metadata()[-1]["params"]["amount"].default == 7
    assert quote(D(100), 1, Plan(rules=[Rule(model="amount")])).price == 93
    with pytest.raises(ValueError):
        Rule(model="amount", params={"amount": 11})


def test_limits():
    with pytest.raises(ValueError):
        Rule(model="step", params={"last": 5, "rate": 10})
    assert quote(D(".01"), 0, Plan(cap=100)).price == D(".01")
    assert quote(D(10), 0, Plan(cap=0)).price == 10
    assert (
        len(
            simulate(Experiment(base=100, cost=50, days=365, plan={}, quantity=1))[
                "series"
            ]
        )
        == 366
    )
