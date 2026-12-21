import { useState } from "react";
import { api } from "../services/api";
import { rubles, useApp } from "../hooks/useApp";
import { ErrorBox } from "./ui";
import type { Lot, Mode } from "../types";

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
      <small>
        {r.status === "fallback" ? "Резервный расчёт · " : ""}
        {r.model} · {r.reasons.join(" · ") || "Нет пояснения"}
      </small>
    </div>
  );
}
