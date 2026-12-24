"""Прогноз дневных нормированных продаж FreshRetailNet. Запуск из backend."""

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from app.experiment.training import FACTORIES, digest, fit, load, write_json

TASK = "fresh-daily-v1"
FILES = {
    "train": "ae7b2407f0121fcb97c6dab95aecc23340b1866d97644e5b49528a5a2e6f2d92",
    "eval": "7d7ef6617e265b683253c8e8498b8a4922d22985212afae107daf16f3be9143d",
}
WINDOWS = {
    "train": ("2024-04-11", "2024-06-04"),
    "validation": ("2024-06-05", "2024-06-18"),
    "calibration": ("2024-06-19", "2024-06-25"),
    "test": ("2024-06-26", "2024-07-02"),
}
COLUMNS = [
    "store_id",
    "product_id",
    "date",
    "hours_sale_sum",
    "stock_on_hand",
    "selling_price",
    "holiday",
    "is_promotion",
]
FEATURES = (
    "lag1",
    "lag2",
    "lag7",
    "lag14",
    "mean3",
    "mean7",
    "mean14",
    "sd14",
    "available_mean",
    "out1",
    "out7",
    "out14",
    "promo1",
    "promo7",
    "discount1",
    "discount7",
    "sin_week",
    "cos_week",
    "weekend",
    "holiday",
)


def read_file(root, name):
    path = root / f"{name}_clean.parquet"
    if digest(path) != FILES[name]:
        raise ValueError(f"Файл {path} не совпадает с версией протокола")
    return pd.read_parquet(path, columns=COLUMNS, engine="pyarrow")


def split_stores(ids):
    stores = np.random.default_rng(7301).permutation(np.unique(ids))
    return dict(
        zip(
            WINDOWS,
            np.split(stores, [len(stores) * i // 10 for i in (7, 8, 9)]),
            strict=True,
        )
    )


def _ordered(frame):
    keys = ["store_id", "product_id", "date"]
    df = frame.sort_values(keys, ignore_index=True)
    if df.duplicated(keys).any() or df[COLUMNS].isna().any().any():
        raise ValueError("Повторы или пропуски в истории")
    # В производной выборке stock_on_hand — число часов дефицита с 06 до 22.
    unavailable = df.stock_on_hand
    if not (
        unavailable.between(0, 16).all()
        and (df.hours_sale_sum >= 0).all()
        and df.selling_price.between(0, 1).all()
    ):
        raise ValueError("Некорректная шкала продаж, скидки или дефицита")
    return df


def prepare(frame, start, end):
    """Каждое окно содержит 14 полных календарных дней предыдущей истории."""
    df = _ordered(frame)
    day, unavailable = df.date, df.stock_on_hand
    complete = (
        df.store_id.eq(df.store_id.shift(14))
        & df.product_id.eq(df.product_id.shift(14))
        & (day - day.shift(14)).eq(pd.Timedelta(days=14))
    )
    selected = day.between(start, end)
    keep = selected & complete & unavailable.eq(0)
    # Граничные строки после смещения исключены complete, окна не переходят между SKU.
    stats = {
        "start": start,
        "end": end,
        "stores": int(df.loc[keep, "store_id"].nunique()),
        "observed": int(selected.sum()),
        "short_history": int((selected & ~complete).sum()),
        "stockouts": int((selected & complete & unavailable.ne(0)).sum()),
        "rows": int(keep.sum()),
    }
    x = _features(df).loc[keep, list(FEATURES)].to_numpy(dtype=np.float64)
    if len(x) == 0 or not np.isfinite(x).all():
        raise ValueError("Нет полных примеров или признаки не определены")
    return x, df.hours_sale_sum[keep].to_numpy(dtype=np.float64), stats


def _features(df):
    y = df.hours_sale_sum
    lag = y.shift(1)
    out = df.stock_on_hand.shift(1) / 16
    discount = 1 - df.selling_price.shift(1)
    promo = df.is_promotion.shift(1)
    weekday = df.date.dt.day_of_week
    avg = lag.rolling(14).mean()
    return pd.DataFrame(
        {
            "lag1": lag,
            "lag2": y.shift(2),
            "lag7": y.shift(7),
            "lag14": y.shift(14),
            "mean3": lag.rolling(3).mean(),
            "mean7": lag.rolling(7).mean(),
            "mean14": avg,
            "sd14": lag.rolling(14).std(ddof=0),
            "available_mean": lag.where(out.eq(0))
            .rolling(14, min_periods=1)
            .mean()
            .fillna(avg),
            "out1": out,
            "out7": out.rolling(7).mean(),
            "out14": out.rolling(14).mean(),
            "promo1": promo,
            "promo7": promo.rolling(7).mean(),
            "discount1": discount,
            "discount7": discount.rolling(7).mean(),
            "sin_week": np.sin(weekday * (2 * np.pi / 7)),
            "cos_week": np.cos(weekday * (2 * np.pi / 7)),
            "weekend": (weekday >= 5).astype(float),
            "holiday": df.holiday,
        }
    )


def next_day(folder, history, *, holiday, key="catboost"):
    """Один SKU магазина. Только прошедшие дни, без продаж и скидки на завтра."""
    df = _ordered(history[COLUMNS])
    if (
        len(df) < 14
        or df.store_id.nunique() != 1
        or df.product_id.nunique() != 1
        or df.date.iloc[-1] - df.date.iloc[-14] != pd.Timedelta(days=13)
        or holiday not in (0, 1)
    ):
        raise ValueError("Нужны 14 дней одного товара магазина и признак праздника")
    tomorrow = df.date.iloc[-1] + pd.Timedelta(days=1)
    future = pd.DataFrame({"date": [tomorrow], "holiday": [int(holiday)]})
    features = _features(pd.concat([df.tail(14), future], ignore_index=True))
    x = features.loc[[14], list(FEATURES)].to_numpy(dtype=np.float64)
    point = float(load(folder, key, TASK, FEATURES).predict(x)[0])
    radius = json.loads((folder / "intervals.json").read_text())[key]
    return {
        "date": tomorrow.date().isoformat(),
        "normalized_sales": point,
        "interval90": [max(0.0, point - radius), point + radius],
    }


def batches(root, splits):
    history = read_file(root, "train")
    groups = split_stores(history.store_id)
    for name in splits:
        start, end = WINDOWS[name]
        data = history
        if name == "test":
            data = pd.concat([history, read_file(root, "eval")], ignore_index=True)
        mask = data.store_id.isin(groups[name]) & data.date.between(
            pd.Timestamp(start) - pd.Timedelta(days=14), end
        )
        yield prepare(data.loc[mask], start, end)


def metrics(y, pred, radius):
    errors = abs(y - pred)
    return {
        "mae": round(float(errors.mean()), 6),
        "rmse": round(float(np.sqrt(np.mean(errors**2))), 6),
        "wape_pct": round(float(100 * errors.sum() / y.sum()), 4),
        "radius90": round(radius, 6),
        "coverage_pct": round(float(100 * np.mean(errors <= radius)), 4),
    }


def baseline(x):
    return x[:, FEATURES.index("mean7")]


def run(root, folder, test):
    result = {"task": TASK, "source_sha256": FILES, "splits": {}, "scores": {}}
    if not test:
        train, valid, cal = batches(root, ["train", "validation", "calibration"])
        x, y, result["splits"]["train"] = train
        vx, vy, result["splits"]["validation"] = valid
        cx, cy, result["splits"]["calibration"] = cal
        radii = {}
        for key in ["mean7", *FACTORIES]:
            print("FreshRetailNet", key, len(x), flush=True)
            predict = (
                baseline
                if key == "mean7"
                else fit(folder, TASK, FEATURES, key, x, y).predict
            )
            errors = np.abs(cy - predict(cx))
            k = min(len(errors), int(np.ceil(0.9 * (len(errors) + 1))))
            radii[key] = float(np.partition(errors, k - 1)[k - 1])
            result["scores"][key] = metrics(vy, predict(vx), radii[key])
        write_json(folder / "intervals.json", radii)
        result["selected"] = min(
            result["scores"], key=lambda k: result["scores"][k]["mae"]
        )
        write_json(folder / "validation.json", result)
    else:
        result["selected"] = json.loads((folder / "validation.json").read_text())[
            "selected"
        ]
        radii = json.loads((folder / "intervals.json").read_text())
        x, y, result["splits"]["test"] = next(batches(root, ["test"]))
        for key in ["mean7", *FACTORIES]:
            predict = (
                baseline
                if key == "mean7"
                else load(folder, key, TASK, FEATURES).predict
            )
            result["scores"][key] = metrics(y, predict(x), radii[key])
        write_json(folder / "test.json", result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["train", "test"])
    parser.add_argument("data", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    run(args.data, args.out, args.mode == "test")
