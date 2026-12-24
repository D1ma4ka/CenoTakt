import { useState } from "react";
import {
  ArrowRight,
  ChartNoAxesCombined,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import { dateLabel, rubles, useApp } from "../hooks/useApp";
import type { Forecast, Lot, Product } from "../types";

type Row = { p: Product; b: Lot; f: Forecast };
type Metric = "sales" | "waste" | "profit" | "cashback";
const units = (n: string | number) =>
  Number(n).toLocaleString("ru-RU", { maximumFractionDigits: 2 }) + " шт.";
const metrics = [
  ["sales", "Продажи"],
  ["waste", "Списания"],
  ["profit", "Прибыль"],
  ["cashback", "Расходы на кэшбэк"],
] as const;

function totals(rows: Row[], key: Metric) {
  // API возвращает строки с двумя знаками после точки. Суммируем в сотых.
  const value =
    rows.reduce((sum, { f }) => sum + Number(f[key].replace(".", "")), 0) / 100;
  return key === "sales" || key === "waste" ? units(value) : rubles(value);
}

function Range({ f, stock }: { f: Forecast; stock: number }) {
  const relative = (x: number) => (100 * x) / stock + "%";
  return (
    <div className="forecast-range">
      <div className="between">
        <b>{units(f.sales)}</b>
        <span>
          {Number(f.sales_p10).toLocaleString("ru")}–{units(f.sales_p90)}
        </span>
      </div>
      <div className="interval" aria-hidden="true">
        <span
          style={{
            left: relative(+f.sales_p10),
            width: relative(+f.sales_p90 - +f.sales_p10),
          }}
        />
        <i style={{ left: relative(+f.sales) }} />
      </div>
    </div>
  );
}

export function BatchForecast({ batch }: { batch: Lot }) {
  const f = batch.forecast || batch.risk_forecast;
  if (!f) return null;
  return (
    <div className="batch-forecast">
      <h3>Продажи до конца срока годности</h3>
      <Range f={f} stock={batch.quantity} />
      <small>
        Среднее и диапазон P10–P90 по сценариям спроса. Остаток {batch.quantity}{" "}
        шт.
      </small>
      <div className="facts">
        <div>
          Списания<b>{units(f.waste)}</b>
        </div>
        <div>
          Прибыль<b>{rubles(f.profit)}</b>
        </div>
        <div>
          Расходы на кэшбэк<b>{rubles(f.cashback)}</b>
        </div>
      </div>
      {f.without_cashback && (
        <p className="without-cashback">
          Без кэшбэка на этот товар ожидаемые продажи партии —{" "}
          {units(f.without_cashback.sales)}, прибыль —{" "}
          {rubles(f.without_cashback.profit)}.
        </p>
      )}
    </div>
  );
}

const pageSize = 3;
export function ForecastPanel() {
  const {
    data: { products, counts, pricing_mode },
    storefront,
  } = useApp();
  const [preferred, choose] = useState<"mlp" | "pace">("mlp");
  const [offset, move] = useState(0);
  const groups: Record<"mlp" | "pace", Row[]> = { mlp: [], pace: [] };
  for (const p of products)
    for (const b of p.batches) {
      if (!b.offer || !b.quantity) continue;
      if (b.forecast) groups.mlp.push({ p, b, f: b.forecast });
      else if (b.risk_forecast) groups.pace.push({ p, b, f: b.risk_forecast });
    }
  const key = groups[preferred].length
    ? preferred
    : preferred === "pace"
      ? "mlp"
      : "pace";
  const rows = groups[key].sort(
    (a, b) => +b.f.waste - +a.f.waste || a.b.days - b.b.days,
  );
  const start = offset >= rows.length ? 0 : offset;
  const demo =
    rows.some(({ b }) => b.calculation?.source === "synthetic") ||
    storefront.includes("store=demo");
  return (
    <section className="forecast-panel" aria-label="Прогноз по партиям">
      <div className="between">
        <h2 className="row">
          <ChartNoAxesCombined />
          Прогноз до конца срока годности
        </h2>
        {!!rows.length && (
          <div className="segments">
            {(["mlp", "pace"] as const).map((id) => (
              <button
                key={id}
                disabled={!groups[id].length}
                aria-pressed={key === id}
                onClick={() => {
                  choose(id);
                  move(0);
                }}
              >
                {id === "mlp" ? "MLP" : "По темпу"} · {groups[id].length}
              </button>
            ))}
          </div>
        )}
      </div>
      {!rows.length ? (
        <p>
          Пока нет партий с прогнозом. Для оценки нужны три полных дня
          наблюдений за продажами или данные сопоставимых акций и трафика.
        </p>
      ) : (
        <>
          <p>
            {demo && "Демоданные · "}Партий в расчёте {rows.length} из{" "}
            {counts.batches}.{" "}
            {pricing_mode === "rules"
              ? "Прогноз по предварительным рекомендациям. На витрине действуют правила."
              : "По действующим рекомендациям."}
          </p>
          <div className="forecast-metrics">
            {metrics.map(([id, label]) => (
              <div key={id}>
                <span>{label}</span>
                <strong>{totals(rows, id)}</strong>
              </div>
            ))}
          </div>
          <div className="forecast-heading between">
            <h3>По ожидаемым списаниям</h3>
            {rows.length > pageSize && (
              <div className="row">
                <small>
                  {start + 1}–{Math.min(start + pageSize, rows.length)} из{" "}
                  {rows.length}
                </small>
                <button
                  className="icon"
                  aria-label="Предыдущие партии"
                  disabled={start === 0}
                  onClick={() => move(start - pageSize)}
                >
                  <ChevronLeft />
                </button>
                <button
                  className="icon"
                  aria-label="Следующие партии"
                  disabled={start + pageSize >= rows.length}
                  onClick={() => move(start + pageSize)}
                >
                  <ChevronRight />
                </button>
              </div>
            )}
          </div>
          {rows.slice(start, start + pageSize).map(({ p, b, f }) => (
            <a className="forecast-lot" key={b.id} href={"#catalog?id=" + p.id}>
              <div>
                <b>{p.name}</b>
                <small>
                  №{b.id} · до {dateLabel(b.expires)} · остаток {b.quantity} шт.
                </small>
              </div>
              <Range f={f} stock={b.quantity} />
              <div className="forecast-loss">
                Списания <b>{units(f.waste)}</b>
              </div>
              <ArrowRight />
            </a>
          ))}
          <small className="forecast-help">
            Точка — средние продажи. Цветная полоса — диапазон P10–P90 по
            сценариям. Длина шкалы равна остатку партии.
          </small>
          <details>
            <summary>Как читать прогноз</summary>
            <p>
              {key === "mlp"
                ? "Нейросеть оценивает спрос по акциям и трафику. Продажи показаны до возвратов, списания включают возвраты."
                : "Модель risk-1.0 использует темп продаж за три дня и семь сценариев спроса. Возвраты отдельно не моделируются."}{" "}
              Прибыль учитывает закупку всего остатка и расходы на кэшбэк.
              Прогноз предполагает сохранение ставки до конца срока каждой
              партии.
            </p>
            <p>
              P10 и P90 — 10-й и 90-й процентили расчётных продаж. Фактические
              продажи могут выйти за эти границы. В итог входят только партии
              выбранной группы.
            </p>
          </details>
        </>
      )}
    </section>
  );
}
