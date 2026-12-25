import { useEffect, useState } from "react";
import { Download, Play, RotateCcw, Save } from "lucide-react";
import { api } from "../services/api";
import { useApp, useRub } from "../hooks/useApp";
import { Page, Field, ErrorBox, Modal } from "../components/ui";
import { Lines } from "../components/Charts";
import { Rules, rule } from "../features/Rules";
import type { Experiment, Simulation, Lot } from "../types";

function exportCSV(a: Simulation, b: Simulation) {
  const csv = [
    "Осталось дней;Базовая цена;Цена A;Кэшбэк A;Цена Б;Кэшбэк Б",
    ...a.series.map((p, i) =>
      [p.day, p.base, p.price, p.saving, b.series[i].price, b.series[i].saving]
        .join(";")
        .replaceAll(".", ","),
    ),
  ].join("\r\n");
  const summary = [
    "",
    "Показатель;A;Б",
    ...(
      [
        ["average", "Средняя цена"],
        ["revenue", "Выручка"],
        ["savings", "Кэшбэк"],
        ["avoided", "Снижение списаний"],
        ["original", "Без акции"],
        ["margin", "С акцией"],
      ] as const
    ).map(([k, label]) => [label, a[k], b[k]].join(";").replaceAll(".", ",")),
  ].join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(
    new Blob(["\ufeff" + csv + "\r\n" + summary], {
      type: "text/csv;charset=utf-8",
    }),
  );
  link.download = "cenotakt.csv";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
export function Lab({ simulator }: { simulator: boolean }) {
  const {
      data: { products, plan, defaults, models, scenarios, pricing_mode },
      reload,
      notify,
    } = useApp(),
    rub = useRub();
  const lots = products.flatMap((p) =>
    p.batches.filter((b) => b.offer).map((b) => ({ p, b })),
  );
  const start = lots.find((l) => l.b.days >= 7 && l.b.days <= 14) || lots[0];
  const [id, choose] = useState(start?.b.id || 0);
  const source = lots.find((l) => l.b.id === id);
  function inputs(b?: Lot) {
    return {
      base: b?.base ?? 100,
      cost: b?.cost ?? 60,
      quantity: b?.quantity ?? 10,
      days: b ? Math.min(b.days, 365) : 7,
    };
  }
  const [x, set] = useState<Experiment>({
    ...inputs(start?.b),
    plan,
    sold: 85,
    baseline: 65,
  });
  const [compare, versus] = useState("linear"),
    [pair, show] = useState<[Simulation, Simulation]>(),
    [error, fail] = useState(""),
    [run, rerun] = useState(0),
    [saving, save] = useState(false),
    [name, rename] = useState(""),
    [issue, report] = useState("");
  const other = scenarios.find((s) => "s:" + s.id === compare);
  const reference = other?.experiment.plan ?? {
    ...defaults,
    rules: [rule(compare)],
  };
  const alt = other?.name ?? models.find((m) => m.id === compare)?.name;
  const key = JSON.stringify(reference);
  useEffect(() => {
    let active = true;
    show(undefined);
    fail("");
    const t = setTimeout(() => {
      Promise.all([
        api<Simulation>("simulate", "POST", x),
        api<Simulation>("simulate", "POST", { ...x, plan: JSON.parse(key) }),
      ])
        .then((v) => {
          if (active) show(v);
        })
        .catch((e) => {
          if (active) fail(e instanceof Error ? e.message : "Ошибка запроса");
        });
    }, 200);
    return () => {
      active = false;
      clearTimeout(t);
    };
  }, [x, key, run]);
  function pick(b: Lot) {
    choose(b.id);
    set({ ...x, ...inputs(b) });
  }
  const limits = [
    ["floor", "Минимум", "₽"],
    ["ceiling", "Максимум", "₽"],
    ["cap", "Предел кэшбэка", "%"],
  ] as const;
  const changedLimits = limits
    .filter(([k]) => Number(x.plan[k]) !== Number(plan[k]))
    .map(
      ([k, label, unit]) =>
        label +
        " " +
        Number(plan[k]).toLocaleString("ru") +
        " → " +
        Number(x.plan[k]).toLocaleString("ru") +
        " " +
        unit,
    );
  async function apply() {
    const message =
      pricing_mode === "auto"
        ? "Сохранить правила для ручного режима? Автоматический расчёт останется включён."
        : "Пересчитать предложения всех доступных партий по правилам A?";
    const impact = changedLimits.length
      ? "\n\nОбщие ограничения изменят расчёт кэшбэка во всём магазине, включая автоматический режим. Цена на кассе останется прежней.\n" +
        changedLimits.join("\n")
      : "";
    if (!confirm(message + impact)) return;
    try {
      await api("pricing", "PUT", x.plan);
      await reload();
      notify(
        pricing_mode === "auto"
          ? "Правила сохранены · включён автоматический расчёт"
          : "Правила применены",
      );
    } catch (e) {
      fail(e instanceof Error ? e.message : "Ошибка запроса");
    }
  }
  const rules = <Rules plan={x.plan} change={(plan) => set({ ...x, plan })} />;
  return (
    <>
      <Page
        title={simulator ? "Симулятор" : "Конструктор цен"}
        description={
          simulator
            ? "Эксперименты не меняют каталог"
            : "Правила выполняются сверху вниз. Модели демонстрационные."
        }
      >
        <div className="row flex-wrap">
          <button className="btn" onClick={() => set({ ...x, plan: defaults })}>
            <RotateCcw />
            Сбросить правила
          </button>
          {simulator ? (
            <button className="btn primary" onClick={() => rerun(run + 1)}>
              <Play />
              Запустить
            </button>
          ) : (
            <button className="btn primary" disabled={!pair} onClick={apply}>
              {pricing_mode === "auto"
                ? "Сохранить правила"
                : "Применить к каталогу"}
            </button>
          )}
        </div>
      </Page>
      {!simulator && !!changedLimits.length && (
        <section className="between" role="status">
          <div>
            <b>Изменятся ограничения для всего магазина</b>
            <p>{changedLimits.join(" · ")}</p>
            <small>
              После сохранения кэшбэк может измениться и в автоматическом
              режиме. Цена на кассе сохранится.
            </small>
          </div>
        </section>
      )}
      <div className="lab">
        <section className="stack">
          <h2>Сценарий A</h2>
          <label>
            Загрузить сценарий
            <select
              value=""
              onChange={(e) => {
                const s = scenarios.find((s) => s.id === +e.target.value);
                if (s) {
                  set(s.experiment);
                  choose(0);
                }
              }}
            >
              <option value="">Выбрать сохранённый</option>
              {scenarios.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </label>
          {!simulator && (
            <>
              {rules}
              <h3>Данные для проверки</h3>
            </>
          )}
          <label>
            Товар
            <select
              value={source?.p.id ?? ""}
              onChange={(e) => {
                const l = lots.find((l) => l.p.id === +e.target.value);
                if (l) pick(l.b);
              }}
            >
              <option value="" disabled>
                Ручные параметры
              </option>
              {products
                .filter((p) => p.batches.some((b) => b.offer))
                .map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
            </select>
          </label>
          {source && (
            <label>
              Партия
              <select
                value={id}
                onChange={(e) =>
                  pick(lots.find((l) => l.b.id === +e.target.value)!.b)
                }
              >
                {source.p.batches
                  .filter((b) => b.offer)
                  .map((b) => (
                    <option key={b.id} value={b.id}>
                      №{b.id} · до {b.expires}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {source && source.b.days > 365 && (
            <p>Горизонт ограничен 365 днями.</p>
          )}
          <div className="grid2">
            {(
              [
                ["base", "Начальная цена, ₽"],
                ["cost", "Себестоимость, ₽"],
                ["days", "Осталось дней"],
                ["quantity", "Количество, шт."],
                ["baseline", "Продажи без акции, %"],
                ["sold", "Продажи с акцией, %"],
              ] as const
            ).map(([k, label]) => (
              <Field
                key={k}
                label={label}
                type="number"
                step={k === "days" || k === "quantity" ? 1 : 0.01}
                value={x[k]}
                onChange={(e) => set({ ...x, [k]: e.target.value })}
              />
            ))}
          </div>
          {simulator && rules}
        </section>
        <div className="stack result">
          <section className="stack">
            <div className="between">
              <h2>Изменение цены</h2>
              <button
                className="btn"
                disabled={!pair}
                onClick={() => pair && exportCSV(...pair)}
              >
                <Download />
                CSV
              </button>
            </div>
            <label>
              Правила Б для тех же входных данных
              <select value={compare} onChange={(e) => versus(e.target.value)}>
                {models.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
                {scenarios.map((s) => (
                  <option key={s.id} value={"s:" + s.id}>
                    {s.name} · сценарий
                  </option>
                ))}
              </select>
            </label>
            <ErrorBox message={error} />
            {pair ? (
              <>
                <Lines
                  primary="Сценарий A"
                  secondary={"Б · " + alt}
                  rows={pair[0].series.map((r, i) => ({
                    label: r.day + " дн.",
                    first: +r.price,
                    second: +pair[1].series[i].price,
                  }))}
                />
                <p>
                  До окончания срока, от начала моделирования до последнего дня
                </p>
                <div className="facts">
                  {pair.map((v, i) => (
                    <div key={i}>
                      {i ? "Б" : "A"} · последний день
                      <b>{rub(v.quote.price, true)}</b>
                      <small>{v.quote.explanation}</small>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              !error && <p>Расчёт…</p>
            )}
            <button
              className="btn primary"
              disabled={!pair}
              onClick={() => {
                report("");
                save(true);
              }}
            >
              <Save />
              Сохранить сценарий A
            </button>
          </section>
          {pair && (
            <section className="stack">
              <h2>Оценка результата</h2>
              <div className="scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Показатель</th>
                      <th>A</th>
                      <th>Б</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(
                      [
                        ["average", "Средняя цена"],
                        ["revenue", "Выручка после кэшбэка"],
                        ["savings", "Кэшбэк"],
                        ["avoided", "Снижение списаний"],
                        ["original", "Результат без акции"],
                        ["margin", "Результат с акцией"],
                      ] as const
                    ).map(([k, name]) => (
                      <tr key={k}>
                        <td>{name}</td>
                        {pair.map((v, i) => (
                          <td key={i}>{rub(v[k], true)}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p>
                Продажи равномерны по дням. Непроданный остаток списывается.
                Результат равен выручке за вычетом кэшбэка и закупки всей
                партии. Доли продаж задаются вручную.
              </p>
            </section>
          )}
        </div>
      </div>
      {saving && (
        <Modal title="Сохранение сценария" close={() => save(false)}>
          <form
            className="stack"
            onSubmit={async (e) => {
              e.preventDefault();
              try {
                await api("scenarios", "POST", { name, experiment: x });
                await reload();
                save(false);
                notify("Сценарий сохранён");
              } catch (e) {
                report(e instanceof Error ? e.message : "Ошибка запроса");
              }
            }}
          >
            <Field
              label="Название сценария"
              value={name}
              onChange={(e) => rename(e.target.value)}
            />
            <ErrorBox message={issue} />
            <button className="btn primary">Сохранить</button>
          </form>
        </Modal>
      )}
    </>
  );
}
