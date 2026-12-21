import { Fragment, useState } from "react";
import { Plus, Pencil, Trash2, ChevronDown, ChevronRight } from "lucide-react";
import { Page, Modal, SymbolBox, ErrorBox } from "../components/ui";
import { Expiration, Offer, units, saving } from "../components/Stock";
import { useApp, rubles, dateLabel } from "../hooks/useApp";
import { Editor } from "../features/Editor";
import { api } from "../services/api";
import type { Lot, Product } from "../types";

const filters: Record<string, (b: Lot) => boolean> = {
  Все: () => true,
  "Нужно допродать": (b) => b.reasons.length > 0,
  "Скоро истекает срок": (b) => b.status === "Истекает",
  "Нет продаж": (b) => !!b.offer && b.sold === 0,
  "Нет в наличии": (b) => b.quantity === 0,
  Просрочено: (b) => b.days < 0,
  "С кэшбэком": (b) => Number(b.offer?.saving) > 0,
};
export function Catalog({ query }: { query: URLSearchParams }) {
  const {
    data: { products, observation },
    reload,
    notify,
  } = useApp();
  const [search, find] = useState(query.get("q") || ""),
    [category, filter] = useState(""),
    [sort, order] = useState("По названию");
  const [status, select] = useState(
    Object.hasOwn(filters, query.get("status") || "")
      ? query.get("status")!
      : "Все",
  );
  const [open, toggle] = useState<number[]>([]),
    [chosen, view] = useState(Number(query.get("id")) || 0);
  const item = products.find((p) => p.id === chosen);
  const [editing, edit] = useState(false),
    [error, fail] = useState("");
  function close() {
    view(0);
    edit(false);
    fail("");
    if (query.has("id")) location.replace("#catalog");
  }
  const found = products.filter(
    (p) =>
      (!category || p.category === category) &&
      [p.name, p.gtin, p.producer]
        .join(" ")
        .toLowerCase()
        .includes(search.trim().toLowerCase()),
  );
  const rows = found.filter((p) => p.batches.some(filters[status]));
  function first(p: Product) {
    return Math.min(
      ...p.batches
        .filter(filters[status])
        .map((b) =>
          sort === "По сроку" ? b.days : Number(b.offer?.price ?? Infinity),
        ),
    );
  }
  rows.sort((a, b) =>
    sort === "По названию"
      ? a.name.localeCompare(b.name, "ru")
      : sort === "По остатку"
        ? units(b) - units(a)
        : first(a) - first(b),
  );
  async function remove(p: Product) {
    if (!confirm("Удалить «" + p.name + "», все партии и связи с кодами?"))
      return;
    try {
      await api("products/" + p.id, "DELETE");
      await reload();
      close();
      notify("Товар удалён");
    } catch (e) {
      fail(e instanceof Error ? e.message : "Ошибка запроса");
    }
  }
  return (
    <>
      <Page
        title="Остатки товаров"
        description={
          "Товаров в выборке — " +
          rows.length +
          " · Подходящих партий — " +
          rows.flatMap((p) => p.batches.filter(filters[status])).length
        }
      >
        <button className="btn primary" onClick={() => edit(true)}>
          <Plus />
          Добавить товар
        </button>
      </Page>
      <section className="stack no-pad">
        <div className="filters">
          <input
            aria-label="Поиск"
            placeholder="Название, GTIN или производитель"
            value={search}
            onChange={(e) => find(e.target.value)}
          />
          <select
            aria-label="Категория"
            value={category}
            onChange={(e) => filter(e.target.value)}
          >
            <option value="">Все категории</option>
            {[...new Set(products.map((p) => p.category))].map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
          <select
            aria-label="Сортировка"
            value={sort}
            onChange={(e) => order(e.target.value)}
          >
            {["По названию", "По сроку", "По остатку", "По цене"].map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </div>
        <div className="chips">
          {Object.keys(filters).map((key) => (
            <button
              key={key}
              aria-pressed={status === key}
              onClick={() => {
                select(key);
                toggle([]);
              }}
            >
              {key}
            </button>
          ))}
        </div>
        <p className="inset">
          Итого по товару — все партии, включая просроченные. В раскрытом списке
          показаны партии по фильтру.
        </p>
        {rows.length ? (
          <div className="scroll">
            <table className="stock">
              <thead>
                <tr>
                  {[
                    "Товар и партии",
                    "Остаток",
                    "Годен до",
                    "На кассе",
                    "После кэшбэка",
                    "Состояние",
                  ].map((s) => (
                    <th key={s}>{s}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((p) => {
                  const batches = p.batches
                    .filter(filters[status])
                    .sort((a, b) => a.days - b.days);
                  const expanded = (status !== "Все") !== open.includes(p.id);
                  const count = batches.filter((b) => b.reasons.length).length;
                  return (
                    <Fragment key={p.id}>
                      <tr className="group-row">
                        <td>
                          <div className="row">
                            <button
                              className="icon"
                              aria-expanded={expanded}
                              aria-label={"Партии " + p.name}
                              onClick={() =>
                                toggle(
                                  open.includes(p.id)
                                    ? open.filter((i) => i !== p.id)
                                    : [...open, p.id],
                                )
                              }
                            >
                              {expanded ? <ChevronDown /> : <ChevronRight />}
                            </button>
                            <button
                              className="row text-left"
                              onClick={() => view(p.id)}
                            >
                              <SymbolBox category={p.category} />
                              <span>
                                {p.name}
                                <small>{p.category}</small>
                              </span>
                            </button>
                          </div>
                        </td>
                        <td>
                          <b>{units(p)} шт.</b>
                        </td>
                        <td colSpan={2}>
                          Партий в товаре · {p.batches.length}
                        </td>
                        <td colSpan={2}>
                          <div className="between">
                            {count ? (
                              <span className="badge orange">
                                Допродать · {count}
                              </span>
                            ) : (
                              <span />
                            )}
                            <button className="link" onClick={() => view(p.id)}>
                              Карточка <ChevronRight />
                            </button>
                          </div>
                        </td>
                      </tr>
                      {expanded &&
                        batches.map((b) => (
                          <tr key={b.id}>
                            <td>
                              <button
                                className="link"
                                onClick={() => view(p.id)}
                              >
                                Партия №{b.id}
                              </button>
                              <small>
                                {b.sold === null
                                  ? "Недостаточно данных о продажах"
                                  : "Продано за " +
                                    observation +
                                    " дн. · " +
                                    b.sold +
                                    " шт."}
                              </small>
                            </td>
                            <td>{b.quantity} шт.</td>
                            <td>
                              <Expiration b={b} />
                            </td>
                            <td>{rubles(b.base)}</td>
                            <td>
                              <Offer b={b} />
                            </td>
                            <td>
                              <span
                                className={
                                  "badge " +
                                  (b.reasons.length
                                    ? "orange"
                                    : b.offer
                                      ? "green"
                                      : "red")
                                }
                              >
                                {b.status}
                              </span>
                              {b.reasons
                                .slice(b.status === "Истекает" ? 1 : 0)
                                .map((r) => (
                                  <small key={r}>{r}</small>
                                ))}
                            </td>
                          </tr>
                        ))}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="pad">Подходящих товаров нет.</p>
        )}
      </section>
      {editing ? (
        <Editor product={item} close={close} />
      ) : (
        item && (
          <Modal title={item.name} close={close}>
            <div className="stack">
              <p>
                Товар №{item.id} · {item.category} · {item.producer} ·{" "}
                {item.pack || "Вес не указан"} · GTIN {item.gtin}
              </p>
              <b>Всего {units(item)} шт.</b>
              {item.batches.map((b) => (
                <div key={b.id} className="block-box stack">
                  <div className="between">
                    <b>
                      Партия №{b.id} · {b.quantity} шт.
                    </b>
                    <span>{b.status}</span>
                  </div>
                  <p>
                    Выпуск {dateLabel(b.made, "2-digit", true)} · Годен до{" "}
                    {dateLabel(b.expires, "2-digit", true)}
                  </p>
                  <p>Закупка {rubles(b.cost)}</p>
                  <div className="facts">
                    <div>
                      На кассе<b>{rubles(b.base)}</b>
                    </div>
                    {b.offer && (
                      <>
                        <div>
                          Экономия<b>{saving(b)}</b>
                        </div>
                        <div>
                          После кэшбэка<b>{rubles(b.offer.price)}</b>
                        </div>
                      </>
                    )}
                  </div>
                  {b.offer && (
                    <>
                      <p>{b.offer.explanation}</p>
                      <a className="link" href={"#customer?batch=" + b.id}>
                        Как видит покупатель <ChevronRight />
                      </a>
                    </>
                  )}
                </div>
              ))}
              <ErrorBox message={error} />
              <div className="between">
                <button className="btn danger" onClick={() => remove(item)}>
                  <Trash2 />
                  Удалить
                </button>
                <button className="btn primary" onClick={() => edit(true)}>
                  <Pencil />
                  Изменить
                </button>
              </div>
            </div>
          </Modal>
        )
      )}
    </>
  );
}
