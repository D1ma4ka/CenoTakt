import { useState } from "react";
import {
  Database,
  Server,
  ScanLine,
  ShoppingCart,
  Receipt,
  Landmark,
  Plug,
  ArrowRight,
} from "lucide-react";
import { useApp } from "../hooks/useApp";
import { Page, ErrorBox } from "../components/ui";
import { api } from "../services/api";
export function Integrations() {
  const { data, reload } = useApp();
  return (
    <>
      <Page
        title="Интеграции"
        description="Состояние локальных компонентов и внешних адаптеров"
      >
        <button className="btn" onClick={reload}>
          Обновить
        </button>
      </Page>
      <div className="cards">
        {Object.entries(data.integrations).map(([name, value], i) => {
          const Icon =
            [Server, Database, ScanLine, ShoppingCart, Receipt, Landmark, Plug][
              i
            ] || Plug;
          return (
            <section className="stack" key={name}>
              <span className="tile green">
                <Icon />
              </span>
              <h2>{name}</h2>
              <span
                className={
                  "badge w-fit " +
                  (i < 2 ? "green" : i === 2 ? "orange" : "neutral")
                }
              >
                {value}
              </span>
            </section>
          );
        })}
      </div>
    </>
  );
}
export function Preferences() {
  const { theme, dark, precision, precise, reload, notify, data, storefront } =
    useApp();
  const [error, fail] = useState("");
  async function reset() {
    if (
      !confirm(
        "Сбросить демобазу? Все изменения товаров, партий, сценариев, связей, истории и правил будут потеряны.",
      )
    )
      return;
    try {
      await api("reset?confirm=RESET_DEMO", "POST");
      await reload();
      notify("Демонстрационные данные восстановлены");
      fail("");
    } catch (e) {
      fail(e instanceof Error ? e.message : "Ошибка запроса");
    }
  }
  return (
    <>
      <Page title="Настройки" description="CenoTakt · Локальная версия 0.1.0" />
      <div className="pair">
        <section className="stack">
          <h2>Отображение</h2>
          <label className="row">
            <input type="checkbox" checked={dark} onChange={theme} />
            Тёмная тема
          </label>
          <label className="row">
            <input type="checkbox" checked={precise} onChange={precision} />
            Копейки в сводке
          </label>
          <a href="#pricing" className="link">
            Настроить модели цен <ArrowRight />
          </a>
        </section>
        {storefront === "#customer?store=demo" && (
          <section className="stack">
            <h2>Демонстрационные данные</h2>
            <p>
              Сейчас товаров в базе · {data.products.length}. Сброс восстановит
              60 товаров, 120 партий и исходные настройки моделей. Изменения
              каталога и сценарии будут удалены.
            </p>
            <button className="btn danger" onClick={reset}>
              Сбросить демобазу
            </button>
            <ErrorBox message={error} />
          </section>
        )}
      </div>
    </>
  );
}
