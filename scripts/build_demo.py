"""Сборка автономного показа из проверенных снимков и результатов, без сети."""

import base64
import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "v2"
FONTS = ROOT / "frontend/node_modules/@fontsource-variable/manrope"


def encode(file):
    return base64.b64encode(file.read_bytes()).decode("ascii")


def build():
    template = Path(__file__).with_name("showcase.html").read_text(encoding="utf-8")
    experiment = json.loads(
        (DOCS / "acceptance/economics.json").read_text(encoding="utf-8")
    )
    precision = json.loads((DOCS / "precision/test.json").read_text(encoding="utf-8"))
    if not (precision["synthetic"] and experiment["synthetic"]):
        raise ValueError("Нужны синтетические данные")
    model = precision["scores"]["all"]["new_mlp"]
    values = {
        "license": html.escape((FONTS / "LICENSE").read_text(encoding="utf-8")),
        "logo": encode(ROOT / "frontend/public/mark.svg"),
        "results": json.dumps(experiment, separators=(",", ":")).replace(
            "<", r"\u003c"
        ),
        "hits": f"{model['hits']:,}".replace(",", " "),
        "lots": f"{model['lots']:,}".replace(",", " "),
        "ratio": model["hit_percent"],
        "accuracy": model["hit_percent"].rstrip("0").replace(".", ","),
    }
    for kind in ("latin", "cyrillic"):
        values[kind] = encode(FONTS / f"files/manrope-{kind}-wght-normal.woff2")
    for key in ("buyer", "forecast", "history"):
        values[key] = encode(DOCS / f"interfaces/{key}.png")
    page = re.sub(r"\[\[(\w+)\]\]", lambda m: values[m[1]], template)
    (DOCS / "acceptance/CenoTakt-2.0.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    build()
