import { useEffect, useState, useRef } from "react";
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
import { Preview } from "../components/Preview";
import { api } from "../services/api";
import type { PublicLot, Storefront } from "../types";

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
              На кассе оплачивается полная цена. Суммы указаны за одну упаковку.
              Предложение может измениться до покупки. Реальных начислений нет.
            </p>
          </details>
        </>
      )}
    </article>
  );
}
export function Customer() {
  const params = new URLSearchParams(location.hash.split("?")[1]);
  const store = params.get("store") || "demo";
  const suffix = store === "demo" ? "" : "?store=" + encodeURIComponent(store);
  const home = "#customer" + suffix;
  const link = (id: number) => home + (suffix ? "&" : "?") + "batch=" + id;
  const id = params.has("batch") ? Number(params.get("batch")) : null;
  const { data, error, reload } = useRemote<Storefront>(
    "customer" + suffix,
    true,
  );
  const [query, search] = useState("");
  const [limit, more] = useState(40);
  const [scan, setScan] = useState(false);
  const [code, input] = useState("");
  const [failure, fail] = useState("");
  const [busy, wait] = useState(false);
  const seq = useRef(0);
  useEffect(() => {
    document.documentElement.dataset.theme = localStorage.theme || "light";
    return () => {
      seq.current++;
    };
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
    if (busy) return;
    const n = ++seq.current;
    wait(true);
    fail("");
    try {
      const result = await api<{
        batch_id: number | null;
        reason: string | null;
      }>("customer/scan", "POST", { store, code: value });
      if (n !== seq.current) return;
      if (!result.batch_id)
        throw Error(result.reason || "Код не связан с конкретной партией.");
      location.hash = link(result.batch_id);
    } catch (e) {
      if (n === seq.current)
        fail(e instanceof Error ? e.message : "Не удалось проверить код");
    } finally {
      if (n === seq.current) wait(false);
    }
  }
  return (
    <div className="storefront">
      <a
        className="link separate"
        target="_blank"
        rel="noopener"
        href={location.hash}
      >
        Открыть отдельно ↗
      </a>
      <div className="customer">
        <div className="buyer-brand">
          <a href={home}>
            <img src="/mark.svg" alt="" width="31" />
            CenoTakt
          </a>
          <span>{store === "demo" ? "Демо" : store}</span>
        </div>
        <main hidden={scan}>
          {error ? (
            <section role="alert">
              {error}
              <button className="btn" onClick={reload}>
                Повторить
              </button>
            </section>
          ) : !data ? (
            <p>Загружаем предложения…</p>
          ) : id !== null ? (
            <>
              <a href={home} className="link">
                <ArrowLeft />
                Все товары
              </a>
              {!item ? (
                <section>
                  <h1>Партия не найдена</h1>
                  <p>Предложение недоступно.</p>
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
                  onChange={(e) => {
                    search(e.target.value);
                    more(40);
                  }}
                />
              </label>
              <p className="disclaimer">
                Цены после кэшбэка · Демо без реальных выплат
              </p>
              {!offers?.length ? (
                <section>Подходящих товаров нет.</section>
              ) : (
                offers.slice(0, limit).map((o) => (
                  <a key={o.id} href={link(o.id)} className="card buyer-item">
                    <SymbolBox category={o.category} />
                    <div>
                      <b>{name(o)}</b>
                      <small>
                        {o.pack || "Вес не указан"} · №{o.id}
                      </small>
                      <small>{expiry(o)}</small>
                    </div>
                    <div>
                      {!o.reason &&
                      o.offer &&
                      o.expires &&
                      o.days !== null &&
                      o.days >= 0 ? (
                        <>
                          <small className="checkout-line">
                            На кассе {rubles(o.offer.base)}
                          </small>
                          <b>{rubles(o.offer.price)}</b>
                          <small>
                            {+o.offer.saving
                              ? "Кэшбэк " + rubles(o.offer.saving)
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
              {offers && offers.length > limit && (
                <button className="btn" onClick={() => more(limit + 40)}>
                  Показать ещё
                </button>
              )}
            </>
          )}
        </main>
        {scan && (
          <Modal
            title="Сканирование"
            close={() => {
              seq.current++;
              wait(false);
              setScan(false);
            }}
          >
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
                  disabled={busy}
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
              {!busy && (
                <Preview
                  reset={() => {
                    input("");
                    fail("");
                  }}
                  onCode={(value) => {
                    input(value);
                    void check(value);
                  }}
                />
              )}
            </div>
          </Modal>
        )}
      </div>
    </div>
  );
}
