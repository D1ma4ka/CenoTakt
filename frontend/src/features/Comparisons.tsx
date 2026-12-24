import { useState } from "react";
import { rubles } from "../hooks/useApp";
import { useRemote } from "../hooks/useRemote";

const groups = {
  all: "Все партии",
  low: "Низкий спрос",
  normal: "Обычный спрос",
  high: "Высокий спрос",
  single: "Одна партия на товар",
  competing: "Конкурирующие партии",
};
const models = {
  mlp: "Нейросеть MLP",
  linear: "Линейная регрессия",
  catboost: "CatBoost",
  math: "Математическая модель",
  direct: "Прямой выбор ставки",
  guarded: "С проверкой выручки",
};
type Offer = {
  sold: string;
  waste: string;
  cashback: string;
  discount: string;
  profit: string;
};
type Score = {
  hit_percent: string;
  price_mae_rub: string;
  sales_mae_units: number;
  profit: string;
};
type Group = {
  offers: Record<"base" | "fixed" | "risk-2.0", Offer>;
  models: Record<keyof typeof models, Score>;
  offer_lots: number;
  model_lots: number;
};
type Benchmarks = {
  synthetic: true;
  discount_percent: number;
  campaign_source: string;
  model_source: string;
  groups: Record<keyof typeof groups, Group>;
};
function number(v: string | number, digits = 2) {
  return Number(v).toLocaleString("ru", { maximumFractionDigits: digits });
}

export function Comparisons() {
  const { data, error, reload } = useRemote<Benchmarks>("store/benchmarks");
  const [key, select] = useState<keyof typeof groups>("all");
  const [view, change] = useState<"offers" | "models">("offers");
  if (error)
    return (
      <section role="alert">
        Не удалось загрузить результаты экспериментов.{" "}
        <button className="link" onClick={reload}>
          Повторить
        </button>
      </section>
    );
  if (!data) return <section>Загрузка результатов экспериментов…</section>;
  const group = data.groups[key];
  const offers = view === "offers";
  const names = {
    base: "Без акции",
    fixed: "Скидка " + data.discount_percent + "%",
    "risk-2.0": "Кэшбэк risk-2.0",
  };
  const labels = offers
    ? [
        "Стратегия",
        "Продажи, шт.",
        "Списания, шт.",
        "Скидка на кассе",
        "Кэшбэк",
        "Прибыль",
      ]
    : [
        "Модель",
        "В допуске 5%",
        "Ошибка цены",
        "Ошибка продаж, шт.",
        "Прибыль",
      ];
  const rows = offers
    ? (Object.keys(names) as (keyof typeof names)[]).map((id) => {
        const r = group.offers[id];
        return [
          names[id],
          number(r.sold),
          number(r.waste),
          rubles(r.discount),
          rubles(r.cashback),
          rubles(r.profit),
        ];
      })
    : (Object.keys(models) as (keyof typeof models)[]).map((id) => {
        const r = group.models[id];
        return [
          models[id],
          number(r.hit_percent, 3) + "%",
          number(r.price_mae_rub, 3) + " ₽",
          number(r.sales_mae_units, 4),
          rubles(r.profit),
        ];
      });
  return (
    <section className="no-pad comparisons">
      <div className="pad stack">
        <div className="between">
          <h2>Сравнение акций и моделей</h2>
          <div className="segments">
            <button aria-pressed={offers} onClick={() => change("offers")}>
              Акции
            </button>
            <button aria-pressed={!offers} onClick={() => change("models")}>
              Модели
            </button>
          </div>
        </div>
        <div className="between">
          <div>
            <b>
              Синтетические данные ·{" "}
              {offers ? data.campaign_source : data.model_source}
            </b>
            <small>
              Партий в выборке —{" "}
              {number(offers ? group.offer_lots : group.model_lots)}.{" "}
              {offers
                ? "Одинаковые потоки покупателей для трёх стратегий."
                : "Ставка фиксирована до истечения срока."}
            </small>
          </div>
          <select
            aria-label="Группа эксперимента"
            value={key}
            onChange={(e) => select(e.target.value as keyof typeof groups)}
          >
            {Object.entries(groups).map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </div>
      </div>
      <div className="scroll">
        <table aria-label={offers ? "Результаты акций" : "Результаты моделей"}>
          <thead>
            <tr>
              {labels.map((label) => (
                <th key={label} scope="col">
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map(([name, ...values]) => (
              <tr key={name}>
                <th scope="row">{name}</th>
                {values.map((v, i) => (
                  <td key={labels[i + 1]} data-label={labels[i + 1]}>
                    {v}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="pad">
        <p>
          {offers
            ? "Продажи указаны за вычетом возвратов. Списания включают возвраты и просроченный остаток. Скидка уменьшает сумму на кассе, кэшбэк учитывается после покупки."
            : "Попадание — цена после кэшбэка в пределах 5% от эталона. Ошибки цены и продаж — средние абсолютные. Точность динамического пересчёта здесь не измерялась."}
        </p>
        <small>
          Прибыль после вычета закупки и кэшбэка. Отрицательная сумма означает
          убыток. Выборки вкладок разные, результаты не отражают фактические
          показатели магазина.
        </small>
      </div>
    </section>
  );
}
