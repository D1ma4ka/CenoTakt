import { useState } from "react";
import { api } from "../services/api";
import { dateLabel, rubles, useApp } from "../hooks/useApp";
import { ErrorBox } from "./ui";
import { useRemote } from "../hooks/useRemote";
import type { Lot, Mode, AdviceEntry } from "../types";

export function Pricing() {
  const {
    data: { pricing_mode },
    reload,
    notify,
  } = useApp();
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const auto = pricing_mode === "auto";
  async function change() {
    const pricing_mode: Mode = auto ? "rules" : "auto";
    if (
      busy ||
      !confirm(
        "Изменить кэшбэк для всех партий магазина? На витрине будут действовать " +
          (auto
            ? "сохранённые правила конструктора"
            : "автоматические рекомендации") +
          ". Суммы на кассе не изменятся.",
      )
    )
      return;
    wait(true);
    fail("");
    try {
      await api<{ pricing_mode: Mode }>("pricing/mode", "PUT", {
        pricing_mode,
      });
      await reload();
      notify("Режим сохранён");
    } catch (e) {
      fail(e instanceof Error ? e.message : "Не удалось изменить режим");
    } finally {
      wait(false);
    }
  }
  return (
    <section className="between">
      <div>
        <h2>Кэшбэк · {auto ? "Автоматически" : "Правила конструктора"}</h2>
        <small>Для всего магазина. Цена на полке и на кассе фиксирована.</small>
      </div>
      <a className="link" href="#pricing">
        Настроить кэшбэк
      </a>
      <button className="btn" disabled={busy} onClick={change}>
        {auto ? "Перейти на правила" : "Включить автоматический расчёт"}
      </button>
      <ErrorBox message={error} />
    </section>
  );
}

export function Advice({ batch }: { batch: Lot }) {
  const {
    data: { pricing_mode },
  } = useApp();
  const r = batch.recommendation;
  const calc = batch.calculation;
  return (
    <div className="advice">
      <b>
        {r.status === "unavailable"
          ? "Рекомендация недоступна"
          : pricing_mode === "rules"
            ? "Предварительная рекомендация"
            : "Действующая рекомендация"}
      </b>
      {r.status !== "unavailable" && (
        <div>
          Кэшбэк {rubles(r.saving)} · После начисления {rubles(r.price)}
        </div>
      )}
      {r.status !== "unavailable" && calc && (
        <>
          <small>
            {batch.forecast
              ? "MLP оценивает спрос. Алгоритм выбирает ставку с наибольшей ожидаемой прибылью в рамках плана."
              : "Расчёт по сроку и темпу продаж. " +
                (calc.fallback_reason || "")}
          </small>
          <small>
            Лимит кэшбэка {Number(calc.cap).toLocaleString("ru")}% · Нижняя
            граница плана {rubles(calc.floor)}
          </small>
          {calc.sales_today != null && calc.feedback != null && (
            <small>
              К {String(calc.hour).padStart(2, "0")}:00 продано{" "}
              {calc.sales_today} шт. по всем партиям товара.
            </small>
          )}
        </>
      )}
      <small>
        {r.status === "fallback" ? "Резервный расчёт · " : ""}
        {r.model} · {r.reasons.join(" · ") || "Нет пояснения"}
      </small>
    </div>
  );
}

function Changes({ batch }: { batch: Lot }) {
  const { data, error, reload } = useRemote<AdviceEntry[]>(
    "batches/" + batch.id + "/recommendations",
    true,
  );
  if (error)
    return (
      <div role="alert">
        {error}
        <button className="link" onClick={reload}>
          Повторить
        </button>
      </div>
    );
  if (!data) return <p>Загружаем историю…</p>;
  if (!data.length)
    return <p>История появится при следующем сохранении данных магазина.</p>;
  return (
    <>
      <small>
        Последние изменения при записи данных. Обновление страницы не создаёт
        записей.
      </small>
      <ol className="advice-entries">
        {data.map(
          ({
            id,
            at,
            mode,
            gtin,
            base,
            quantity,
            recommendation: r,
            applied_saving: saving,
            fallback_reason,
          }) => (
            <li key={id}>
              <div className="between">
                <time dateTime={at}>
                  {dateLabel(at.slice(0, 10), "short", true)} ·{" "}
                  {at.slice(11, 19)}
                </time>
                <b>
                  {saving === null
                    ? "Недоступно"
                    : "На витрине кэшбэк " + rubles(saving)}
                </b>
              </div>
              <div>
                {mode === "auto" ? "Автоматически" : "Правила"} ·{" "}
                {r.saving === null
                  ? "Нет рекомендации"
                  : "Рекомендовано " + rubles(r.saving)}
              </div>
              <small>
                GTIN {gtin} · {quantity} шт. · На кассе {rubles(base)}
              </small>
              <small>
                {r.model} · {r.reasons.join(" · ")}{" "}
                {r.saving !== null && fallback_reason}
              </small>
            </li>
          ),
        )}
      </ol>
    </>
  );
}

export function AdviceHistory({ batch }: { batch: Lot }) {
  const [open, toggle] = useState(false);
  return (
    <details
      className="advice-history"
      onToggle={(e) => toggle(e.currentTarget.open)}
    >
      <summary>История рекомендаций</summary>
      {open && <Changes batch={batch} />}
    </details>
  );
}
