"""Выборка из зафиксированных экспериментов, без пересчёта и чтения данных магазина."""

import json

from app.core.database import root

GROUPS = ("all", "normal", "low", "high", "single", "competing")
MODELS = ("linear", "catboost", "mlp", "math", "direct", "guarded")


def results():
    folder = root / "docs" / "v2"
    offers = json.loads(
        (folder / "stage2" / "validation.json").read_text(encoding="utf-8")
    )
    models = json.loads(
        (folder / "precision" / "test.json").read_text(encoding="utf-8")
    )
    if not (offers["synthetic"] and models["synthetic"]):
        raise ValueError("Неверный источник сравнения")
    groups = {}
    for key in GROUPS:
        strategies = offers["scores"][key]
        scores = models["scores"][key]
        groups[key] = {
            "offers": {
                name: {
                    k: strategies[name][k]
                    for k in ("sold", "waste", "discount", "cashback", "profit")
                }
                for name in ("base", "fixed", "risk-2.0")
            },
            "offer_lots": strategies["base"]["lots"],
            "models": {
                name: {
                    k: scores["new_" + name][k]
                    for k in (
                        "hit_percent",
                        "price_mae_rub",
                        "sales_mae_units",
                        "profit",
                    )
                }
                for name in MODELS
            },
            "model_lots": scores["base"]["lots"],
        }
    return {
        "synthetic": True,
        "campaign_source": offers["generator"],
        "discount_percent": offers["fixed_discount_percent"],
        "model_source": models["version"],
        "groups": groups,
    }
