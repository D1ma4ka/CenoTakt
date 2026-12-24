"""Журнал изменений по партиям. Чтение каталога ничего не записывает."""

from datetime import datetime

from sqlalchemy import func, select

from app.models.tables import AdviceChange


def snapshot_advice(db, items):
    sid = db.info["store"]
    latest = (
        select(func.max(AdviceChange.id))
        .where(AdviceChange.store_id == sid)
        .group_by(AdviceChange.batch_id)
    )
    previous = dict(
        db.execute(
            select(AdviceChange.batch_id, AdviceChange.payload).where(
                AdviceChange.id.in_(latest)
            )
        ).all()
    )
    at = datetime.now()
    rows = []
    for p in items:
        for b in p["batches"]:
            calc = b["calculation"]
            offer = b["offer"]
            payload = {
                "gtin": p["gtin"],
                "base": str(b["base"]),
                "quantity": b["quantity"],
                "mode": calc["mode"],
                "source": calc["source"],
                "fallback_reason": calc.get("fallback_reason"),
                "recommendation": b["recommendation"].model_dump(mode="json"),
                "applied_saving": str(offer.saving) if offer else None,
            }
            if previous.get(b["id"]) != payload:
                rows.append(
                    {"store_id": sid, "batch_id": b["id"], "at": at, "payload": payload}
                )
    if rows:
        db.execute(AdviceChange.__table__.insert(), rows)
