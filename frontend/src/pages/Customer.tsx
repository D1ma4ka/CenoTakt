import { useEffect, useState } from "react";
import {
  ArrowLeft,
  CalendarClock,
  ChevronRight,
  ScanLine,
  Search,
  Tag,
  TriangleAlert,
} from "lucide-react";
import { useRemote } from "../hooks/useRemote";
import { rubles, dateLabel } from "../hooks/useApp";
import { daysLeft } from "../components/Stock";
import { Modal, SymbolBox, Field, ErrorBox } from "../components/ui";
import { Preview } from "./Scanner";
import { api } from "../services/api";
import type { PublicLot, Scan, Storefront } from "../types";

function name(item: PublicLot) {
  return item.pack && item.name.endsWith(" · " + item.pack)
    ? item.name.slice(0, -item.pack.length - 3)
    : item.name;
}
function expiry(item: PublicLot) {
  if (!item.expires || item.days === null) return "Срок годности неизвестен";
  return "Годен до " + dateLabel(item.expires, "2-digit", true);
}
function detail(item: PublicLot) {
  const o = item.offer;
  const reason =
    item.reason ||
    (!item.expires || item.days === null
      ? "Срок годности неизвестен"
      : item.days < 0
        ? "Срок годности истёк"
        : !o
          ? "Предложение недоступно"
          : "");
  return (
    <article className="ticket">
      <div className="product-title">
        <SymbolBox category={item.category} />
        <div>
          <h1>{name(item)}</h1>
          <p>
            {item.pack || "Объём или вес не указан"} · Партия №{item.id}
          </p>
        </div>
      </div>
      {reason || !o ? (
        <div className="unavailable">
          <TriangleAlert />
          {reason}
        </div>
      ) : (
        <div className="ticket-price">
          <div>После кэшбэка</div>
          <strong>{rubles(o.price)}</strong>
          <span>
            <Tag />
            Экономия {rubles(o.saving)} ·{" "}
            {Number(o.percent).toLocaleString("ru")}%
          </span>
        </div>
      )}
      <div className="shelf">
        <CalendarClock />
        <div>
          <b>{expiry(item)}</b>
          {item.days !== null && (
            <p>
              {item.days > 0
                ? "Осталось " + daysLeft(item.days)
                : daysLeft(item.days)}
            </p>
          )}
        </div>
      </div>
      {!reason && o && (
        <>
          <div className="payment">
            <div className="between">
              К оплате на кассе <b>{rubles(o.base)}</b>
            </div>
            <div className="between">
              Кэшбэк после покупки <b>{rubles(o.saving)}</b>
            </div>
          </div>
          <details>
            <summary>Условия предложения</summary>
            <p>
              На кассе оплачивается полная цена. Кэшбэк по этой партии
              учитывается позже. Дополнительная банковская выгода 2% (
              {rubles(o.bonus)}) показана для примера и не включена в итог.
            </p>
          </details>
        </>
      )}
    </article>
  );
}
function lookup() {
  return Number(new URLSearchParams(location.hash.split("?")[1]).get("batch"));
}
export function Customer() {
  const { data, error, reload } = useRemote<Storefront>("customer", true);
  const [id, choose] = useState(lookup),
    [query, search] = useState(""),
    [scan, setScan] = useState(false),
    [code, input] = useState(""),
    [failure, fail] = useState(""),
    [busy, wait] = useState(false);
  const [match, identify] = useState<Scan>();
  useEffect(() => {
    document.documentElement.dataset.theme = localStorage.theme || "light";
    const changed = () => {
      choose(lookup());
      identify((previous) =>
        previous?.batch_id === lookup() ? previous : undefined,
      );
    };
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);
  const item = data?.offers.find((o) => o.id === id);
  const offers = data?.offers
    .filter((o) =>
      [o.name, o.gtin, o.category]
        .join(" ")
        .toLowerCase()
        .includes(query.toLowerCase().trim()),
    )
    .sort(
      (a, b) =>
        Number(!!b.offer) - Number(!!a.offer) ||
        (a.days ?? Infinity) - (b.days ?? Infinity),
    );
  async function check(value: string) {
    wait(true);
    fail("");
    try {
      const result = await api<Scan>("scan", "POST", { code: value });
      if (!result.product_id) throw Error("Товар не найден");
      if (result.conflict)
        throw Error(
          "Срок в коде не совпадает с партией. Предложение не подтверждено.",
        );
      if (!result.batch_id)
        throw Error(
          "Код не связан с конкретной партией. Срок и предложение не подтверждены.",
        );
      await reload();
      identify(result);
      setScan(false);
      location.hash = "customer?batch=" + result.batch_id;
    } catch (e) {
      fail(e instanceof Error ? e.message : "Не удалось проверить код");
    } finally {
      wait(false);
    }
  }
  return (
    <div className="customer">
      <div className="buyer-brand">
        <a href="#customer">
          <img src="/mark.svg" alt="" width="31" />
          CenoTakt
        </a>
        <span>Демо</span>
      </div>
      <main>
        {error ? (
          <section role="alert">
            {error}
            <button className="btn" onClick={reload}>
              Повторить
            </button>
          </section>
        ) : !data ? (
          <p>Загружаем предложения…</p>
        ) : id ? (
          <>
            <a href="#customer" className="link">
              <ArrowLeft />
              Все товары
            </a>
            {!item ? (
              <section>
                <h1>Партия не найдена</h1>
                <p>Предложение недоступно.</p>
              </section>
            ) : match &&
              (item.gtin !== match.mark.gtin ||
                (match.mark.expiry && item.expires !== match.mark.expiry)) ? (
              <section>
                <h1>Данные не совпадают</h1>
                <p>Срок и предложение не подтверждены.</p>
              </section>
            ) : (
              detail(item)
            )}
            <p className="disclaimer">
              Пример предложения. Реальных выплат нет.
            </p>
          </>
        ) : (
          <>
            <h1>Ваши предложения</h1>
            <button
              className="btn primary scan-action"
              onClick={() => {
                fail("");
                input("");
                setScan(true);
              }}
            >
              <ScanLine />
              Сканировать товар
            </button>
            <label className="buyer-search">
              <Search />
              <input
                aria-label="Поиск товара"
                placeholder="Название товара или GTIN"
                value={query}
                onChange={(e) => search(e.target.value)}
              />
            </label>
            <p className="disclaimer">
              Цены после кэшбэка · Демо без реальных выплат
            </p>
            {!offers?.length ? (
              <section>Подходящих товаров нет.</section>
            ) : (
              offers.map((o) => (
                <a
                  key={o.id}
                  href={"#customer?batch=" + o.id}
                  className="card buyer-item"
                >
                  <SymbolBox category={o.category} />
                  <div>
                    <b>{name(o)}</b>
                    <small>
                      {o.pack || "Вес не указан"} · №{o.id}
                    </small>
                    <small>{expiry(o)}</small>
                  </div>
                  <div>
                    {o.offer && o.expires && o.days !== null && o.days >= 0 ? (
                      <>
                        <b>{rubles(o.offer.price)}</b>
                        <small>
                          {+o.offer.saving
                            ? "−" + rubles(o.offer.saving)
                            : "Без кэшбэка"}
                        </small>
                      </>
                    ) : (
                      <small>{o.reason || "Недоступно"}</small>
                    )}
                  </div>
                  <ChevronRight />
                </a>
              ))
            )}
          </>
        )}
      </main>
      {scan && (
        <Modal title="Сканирование" close={() => setScan(false)}>
          <div className="stack">
            <form
              className="stack"
              onSubmit={(e) => {
                e.preventDefault();
                void check(code);
              }}
            >
              <Field
                label="Текст кода"
                value={code}
                placeholder="(01)GTIN(21)Серия"
                onChange={(e) => {
                  input(e.target.value);
                  fail("");
                }}
              />
              <button className="btn primary" disabled={busy}>
                {busy ? "Проверяем…" : "Показать предложение"}
              </button>
            </form>
            {data?.example && (
              <button
                className="btn"
                disabled={busy}
                onClick={() => {
                  input(data.example!);
                  void check(data.example!);
                }}
              >
                Пример кода
              </button>
            )}
            <ErrorBox message={failure} />
            <Preview />
          </div>
        </Modal>
      )}
    </div>
  );
}
