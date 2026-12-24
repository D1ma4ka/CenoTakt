import { useState } from "react";
import {
  ArrowRight,
  Boxes,
  CalendarDays,
  Clock3,
  Layers3,
  Package,
  Timer,
  TrendingUp,
  TriangleAlert,
} from "lucide-react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  ResponsiveContainer,
} from "recharts";
import { useApp, dateLabel, rubles } from "../hooks/useApp";
import { useRemote } from "../hooks/useRemote";
import { Page, SymbolBox } from "../components/ui";
import { Expiration, Offer } from "../components/Stock";
import { ForecastPanel } from "../features/Forecast";
import type { Report } from "../types";

function Finance() {
  const [days, period] = useState(90),
    [group, groupBy] = useState("week");
  const { data, error, reload } = useRemote<Report | null>(
    "store/report?days=" + days + "&group=" + group,
    true,
  );
  const cash = (v: number | null) => (v == null ? "Нет оценки" : rubles(v));
  return (
    <>
      <div className="between report-heading">
        <div>
          <h2>Продажи и списания</h2>
          <small>Модельные показатели</small>
          {data && (
            <p>
              {dateLabel(data.start, "long", true)} —{" "}
              {dateLabel(data.end, "long", true)} · закрытые дни
            </p>
          )}
        </div>
        <select
          aria-label="Период отчёта"
          value={days}
          onChange={(e) => period(+e.target.value)}
        >
          {[30, 90, 180].map((d) => (
            <option key={d} value={d}>
              {d} дней
            </option>
          ))}
        </select>
      </div>
      {error ? (
        <section role="alert">
          {error}{" "}
          <button className="btn" onClick={reload}>
            Повторить
          </button>
        </section>
      ) : !data ? (
        <section>
          {data === null
            ? "Недостаточно данных за выбранный период"
            : "Загрузка операций…"}
        </section>
      ) : (
        <>
          <div className="split finance">
            <section>
              <div className="between">
                <h2>Выручка по предложениям</h2>
                <div className="segments">
                  {["week", "month"].map((g, i) => (
                    <button
                      key={g}
                      aria-pressed={group === g}
                      onClick={() => groupBy(g)}
                    >
                      {i ? "По месяцам" : "По неделям"}
                    </button>
                  ))}
                </div>
              </div>
              <div className="facts">
                {(
                  [
                    ["На кассе", data.gross],
                    ["Кэшбэк", data.cashback],
                    ["После расходов", data.net],
                  ] as const
                ).map(([label, v]) => (
                  <div key={label}>
                    {label}
                    <b>{cash(v)}</b>
                  </div>
                ))}
              </div>
              <div className="plot">
                <ResponsiveContainer
                  width="100%"
                  height="100%"
                  initialDimension={{ width: 500, height: 210 }}
                >
                  <BarChart
                    data={data.series}
                    margin={{ top: 8, right: 8, left: 0, bottom: 3 }}
                  >
                    <CartesianGrid
                      vertical={false}
                      stroke="var(--border)"
                      strokeDasharray="4 4"
                    />
                    <XAxis
                      dataKey="start"
                      tickFormatter={(v) => dateLabel(v)}
                      minTickGap={18}
                      tickLine={false}
                      axisLine={false}
                      fontSize={11}
                      stroke="var(--muted)"
                    />
                    <YAxis
                      tickFormatter={(v) => v.toLocaleString("ru") + " ₽"}
                      width={72}
                      tickLine={false}
                      axisLine={false}
                      fontSize={11}
                      stroke="var(--muted)"
                    />
                    <Tooltip
                      contentStyle={{
                        background: "var(--card)",
                        border: "1px solid var(--border)",
                        borderRadius: 10,
                      }}
                      cursor={{ fill: "var(--bg)" }}
                      formatter={(v) => cash(Number(v))}
                      labelFormatter={(v) => {
                        const r = data.series.find((d) => d.start === v);
                        return r
                          ? dateLabel(r.start) + " — " + dateLabel(r.end)
                          : "";
                      }}
                    />
                    <Bar
                      name="На кассе"
                      dataKey="gross"
                      fill="#08ae85"
                      radius={[4, 4, 0, 0]}
                      maxBarSize={38}
                      isAnimationActive={false}
                    />
                    <Bar
                      name="Кэшбэк"
                      dataKey="cashback"
                      fill="#9a86ef"
                      radius={[4, 4, 0, 0]}
                      maxBarSize={38}
                      isAnimationActive={false}
                    />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <div className="row graph-key">
                <i />
                На кассе
                <i />
                Кэшбэк
              </div>
              <div className="highlight">
                <TrendingUp />
                <div>
                  Дополнительная выручка на кассе<small>Модельная оценка</small>
                </div>
                <b>{cash(data.increment)}</b>
              </div>
              <p>
                Доля магазина в кэшбэке по сценарию — {data.store_share}%.
                Учтены возвраты и отмены.
              </p>
            </section>
            <section className="stack losses">
              <h2>Потери от списаний</h2>
              <p>По закупочной стоимости за тот же период</p>
              {(
                [
                  ["Без CenoTakt", "Модельная оценка", data.baseline],
                  ["С CenoTakt", "Списано по журналу", data.recorded],
                ] as const
              ).map(([label, sub, v], i) => (
                <div key={label}>
                  <div className="between">
                    <div>
                      {label}
                      <small>{sub}</small>
                    </div>
                    <b>{v === null ? "Нет данных" : cash(v)}</b>
                  </div>
                  {data.baseline !== null && v !== null && (
                    <div className="meter">
                      <div
                        style={{
                          width: (100 * v) / (data.baseline || 1) + "%",
                          background: i ? "#08ae85" : "#a2afbf",
                        }}
                      />
                    </div>
                  )}
                </div>
              ))}
              {data.missing_cost ? (
                <p role="status">Не хватает закупочных цен для сравнения.</p>
              ) : (
                <div className="highlight">
                  <div>
                    Модельное снижение<b>{cash(data.difference)}</b>
                  </div>
                  {data.percent !== null && (
                    <span className="badge green">
                      −{data.percent.toLocaleString("ru")}%
                    </span>
                  )}
                </div>
              )}
              <p>
                Модель предполагает, что без программы {data.uplift}% проданных
                по предложениям единиц остались бы непроданными и были бы
                списаны. Контрольной группы нет.
              </p>
            </section>
          </div>
          <details className="ledger-grid">
            <summary>
              Детализация {group === "week" ? "по неделям" : "по месяцам"}
            </summary>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    {[
                      "Период",
                      "На кассе",
                      "Кэшбэк",
                      "После расходов",
                      "Доп. выручка¹",
                      "Списано",
                      "Без программы¹",
                    ].map((t) => (
                      <th key={t}>{t}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.series.map((r) => (
                    <tr key={r.start}>
                      <td>
                        {dateLabel(r.start)} — {dateLabel(r.end)}
                      </td>
                      {[
                        r.gross,
                        r.cashback,
                        r.net,
                        r.increment,
                        r.recorded,
                        r.baseline,
                      ].map((v, i) => (
                        <td key={i}>{v === null ? "Нет данных" : cash(v)}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="pad">
              ¹ Модельная оценка. Крайние периоды включают только дни выбранного
              интервала.
            </p>
          </details>
        </>
      )}
    </>
  );
}

export function Store() {
  const {
    data: { products, today, soon, observation, counts, pricing_mode },
  } = useApp();
  const lots = products.flatMap((p) => p.batches.map((b) => ({ p, b })));
  const near = lots
    .filter(({ b }) => b.reasons.length)
    .sort((a, b) => a.b.days - b.b.days || b.b.quantity - a.b.quantity);
  const available = lots.filter((l) => l.b.offer);
  const known = available.filter(({ b }) => b.risk !== null);

  const cards = [
    {
      name: "Товары",
      href: "#catalog?view=skus",
      value: counts.skus,
      Icon: Package,
      tone: "green",
      sub: "Уникальные позиции",
    },
    {
      name: "Остаток, шт.",
      href: "#catalog?status=С остатком&sort=По остатку",
      value: counts.units.toLocaleString("ru"),
      Icon: Boxes,
      tone: "blue",
      sub: "Включая просроченные",
    },
    {
      name: "Партии",
      href: "#catalog?status=Все партии",
      value: counts.batches,
      Icon: Layers3,
      tone: "violet",
      sub: "В продаже · " + available.length,
    },
    {
      name: "Скоро истекает",
      href: "#catalog?status=Скоро истекает срок",
      value: counts.expiring_batches,
      Icon: Timer,
      tone: "orange",
      sub: "Партий с остатком",
    },
    {
      name: "Просрочено",
      href: "#catalog?status=Просрочено",
      value: counts.expired_batches,
      Icon: TriangleAlert,
      tone: "red",
      sub: "Партий с остатком",
    },
  ];
  return (
    <>
      <Page
        title="Кабинет магазина"
        description={
          pricing_mode === "auto"
            ? "Предложения рассчитываются автоматически"
            : "Действуют правила конструктора"
        }
      >
        <div className="date">
          <CalendarDays />
          {dateLabel(today, "long", true)}
        </div>
      </Page>
      <div className="kpis counts">
        {cards.map(({ name, value, Icon, tone, sub, href }) => (
          <a href={href} key={name}>
            <section className="stock-card">
              <div className="between">
                <div>
                  {name}
                  <strong>{value}</strong>
                </div>
                <span className={"tile " + tone}>
                  <Icon />
                </span>
              </div>
              <small>{sub}</small>
            </section>
          </a>
        ))}
      </div>
      <ForecastPanel />
      <section className="no-pad urgent">
        <div className="between pad">
          <h2 className="row">
            <Clock3 />
            Нужно допродать <span className="badge orange">{near.length}</span>
          </h2>
          <a className="link" href="#catalog?status=Нужно допродать">
            Все партии <ArrowRight />
          </a>
        </div>
        {!near.length ? (
          <p className="inset">Предупреждений по имеющимся данным нет.</p>
        ) : (
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  {[
                    "Товар и партия",
                    "Остаток",
                    "Годен до",
                    "Причина",
                    "После кэшбэка",
                  ].map((key) => (
                    <th key={key}>{key}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {near.slice(0, 4).map(({ p, b }) => (
                  <tr key={b.id}>
                    <td>
                      <a href={"#catalog?id=" + p.id} className="row">
                        <SymbolBox category={p.category} />
                        <div>
                          {p.name}
                          <small>Партия №{b.id}</small>
                        </div>
                      </a>
                    </td>
                    <td>
                      <b>{b.quantity} шт.</b>
                    </td>
                    <td>
                      <Expiration b={b} />
                    </td>
                    <td>
                      <span
                        className={"badge " + (b.days < 2 ? "red" : "orange")}
                      >
                        {b.reasons[0]}
                      </span>
                      {b.reasons[1] ? (
                        <small>{b.reasons[1]}</small>
                      ) : b.sold === null ? (
                        <small>Недостаточно данных о продажах</small>
                      ) : null}
                    </td>
                    <td>
                      <Offer b={b} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="outlook">
          <TriangleAlert />
          <div>
            <b>
              Прогноз списаний ·{" "}
              {known.length
                ? known.reduce((n, { b }) => n + b.risk!, 0) + " шт. под риском"
                : "недостаточно данных"}
            </b>
            <small>
              Темп за {observation} полных дн. · Для{" "}
              {available.length - known.length} партий не хватает истории. Порог
              близкого срока — {soon} дн.
            </small>
          </div>
        </div>
      </section>
      <Finance />
    </>
  );
}
