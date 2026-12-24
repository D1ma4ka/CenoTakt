import { useState } from "react";
import {
  CalendarDays,
  Package,
  Clock3,
  Wallet,
  TrendingDown,
  Layers,
  Settings2,
  ChartSpline,
  Check,
  Activity,
} from "lucide-react";
import { useApp, useRub, dateLabel } from "../hooks/useApp";
import { Page } from "../components/ui";
import { Comparisons } from "../features/Comparisons";
import { Lines, Bars, Spark } from "../components/Charts";
const segments = [
  ["Более 7 дней", "#08ad84"],
  ["4–7 дней", "#62d6bb"],
  ["2–3 дня", "#f7b547"],
  ["До 1 дня", "#fa726c"],
];
function Expiry() {
  const {
    data: { metrics: m },
  } = useApp();
  const counts = [...m.expiry].reverse();
  let offset = 0;
  return (
    <section>
      <h2>Сроки годности</h2>
      <p>Партии в продаже</p>
      <div className="expiry">
        <div className="donut">
          <svg viewBox="0 0 120 120">
            <circle
              cx="60"
              cy="60"
              r="51"
              fill="none"
              stroke="var(--bg)"
              strokeWidth="13"
            />
            {counts.map((n, i) => {
              const fraction = (n / (m.batches || 1)) * 100;
              const start = offset;
              offset += fraction;
              return n ? (
                <circle
                  key={i}
                  pathLength="100"
                  cx="60"
                  cy="60"
                  r="51"
                  strokeWidth="13"
                  fill="none"
                  stroke={segments[i][1]}
                  strokeDasharray={Math.max(0.1, fraction - 0.75) + " 100"}
                  strokeDashoffset={-start}
                />
              ) : null;
            })}
          </svg>
          <div>
            <strong>{m.batches}</strong>
            <p>партий</p>
          </div>
        </div>
        <div className="key">
          {segments.map(([label, color], i) => (
            <div key={label}>
              <i style={{ background: color }} />
              {label}
              <b>{counts[i]}</b>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
export function Dashboard() {
  const {
      data: { metrics: m, products, events, history, today },
    } = useApp(),
    rub = useRub();
  const [period, setPeriod] = useState(14);
  const lots = products.flatMap((p) => p.batches.map((b) => ({ p, b })));
  const cards = [
    {
      label: "Товары",
      value: products.length,
      sub: lots.length + " партий",
      Icon: Package,
      color: "green",
      values: history.map((s) => s.batches),
      hint: "График партий в продаже",
    },
    {
      label: "Истекает срок",
      value: m.urgent,
      sub: "В течение 3 дней",
      Icon: Clock3,
      color: "orange",
      values: history.map((s) => s.expiring),
      hint: "График партий со сроком до 3 дней",
    },
    {
      label: "Экономия покупателей",
      value: rub(m.savings),
      sub: "Оценка кэшбэка",
      Icon: Wallet,
      color: "violet",
      values: history.map((s) => s.savings),
      hint: "При продаже всего доступного остатка",
    },
    {
      label: "Снижение потерь",
      value: rub(m.avoided),
      sub: "Оценка списаний",
      Icon: TrendingDown,
      color: "blue",
      values: history.map((s) => s.avoided),
      hint: "Если дополнительно продать 20% уценённого остатка со сроком до 3 дней",
    },
  ];
  return (
    <>
      <Page
        title="Аналитика"
        description="Оценки по текущим остаткам и история цен"
      >
        <div className="date">
          <CalendarDays />
          {dateLabel(today, "long", true)}
        </div>
      </Page>
      <div className="kpis">
        {cards.map(({ label, value, sub, Icon, color, values, hint }) => (
          <section className={"kpi " + color} key={label} title={hint}>
            <div className="row">
              <span className={"tile " + color}>
                <Icon />
              </span>
              {label}
            </div>
            <strong>{value}</strong>
            <small>{sub}</small>
            <Spark color={color} values={values.slice(-10)} />
          </section>
        ))}
      </div>
      <Comparisons />
      <div className="split">
        <section>
          <div className="between">
            <h2>Динамика цен</h2>
            <select
              aria-label="Период"
              value={period}
              onChange={(e) => setPeriod(+e.target.value)}
            >
              {[7, 14, 30].map((v) => (
                <option key={v} value={v}>
                  {v} дней
                </option>
              ))}
            </select>
          </div>
          <Lines
            rows={history
              .filter(
                (h) =>
                  Date.parse(today) - Date.parse(h.day) < period * 86400000,
              )
              .map((h) => ({
                label: dateLabel(h.day),
                first: h.price,
                second: h.base,
              }))}
          />
        </section>
        <Expiry />
      </div>

      <>
        <div className="pair">
          <section>
            <h2>Распределение скидок</h2>
            <p>Доступные партии по размеру кэшбэка</p>
            <Bars
              unit="партий"
              rows={[
                "Без скидки",
                "До 10%",
                "10–20%",
                "20–30%",
                "Свыше 30%",
              ].map((name, i) => ({ name, value: m.discounts[i] }))}
            />
          </section>
          <section>
            <h2>Правила конструктора</h2>
            <p>Оценка кэшбэка за весь остаток с исходными параметрами</p>
            <Bars unit="₽" rows={m.models} />
          </section>
        </div>
        <section>
          <h2>Базовый и экспериментальный сценарии</h2>
          <div className="facts">
            <div>
              Базовая стоимость<b>{rub(m.stock, true)}</b>
            </div>
            <div>
              После кэшбэка<b>{rub(m.net, true)}</b>
            </div>
            <div>
              С динамической ценой
              <b>
                {m.dynamic} из {products.length}
              </b>
            </div>
          </div>
          <p>
            Остатки и средние цены взяты из каталога магазина. В демомагазине
            история до запуска синтетическая. Экономия предполагает продажу
            всего остатка. Снижение потерь отдельно оценивается по закупочной
            цене при дополнительной продаже 20% уценённых остатков со сроком до
            трёх дней. Выручка по операциям показана в обзоре.
          </p>
        </section>
      </>
      <section>
        <h2>Последние действия</h2>
        <div className="feed">
          {events.slice(0, 5).map(({ id, message, at }) => {
            const Icon = message.includes("цен")
              ? ChartSpline
              : message.includes("модель")
                ? Settings2
                : message.includes("сценарии")
                  ? Layers
                  : message.includes("каталог")
                    ? Check
                    : Activity;
            return (
              <div className="row" key={id}>
                <span className="tile green">
                  <Icon />
                </span>
                <div>
                  {message}
                  <small>
                    {dateLabel(at.slice(0, 10))}, {at.slice(11, 16)}
                  </small>
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </>
  );
}
