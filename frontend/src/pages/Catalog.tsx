import { useState } from "react";
import { Plus, Pencil, Trash2, ScanLine } from "lucide-react";
import { Page, Modal, SymbolBox, ErrorBox } from "../components/ui";
import { useApp, useRub, dateLabel } from "../hooks/useApp";
import { Editor } from "../features/Editor";
import { api } from "../services/api";
import type { Product } from "../types";
import { Scanner } from "./Scanner";
export function Catalog({
  customer,
  query,
}: {
  customer: boolean;
  query: URLSearchParams;
}) {
  const {
      data: { products },
      reload,
      notify,
    } = useApp(),
    rub = useRub();
  const [search, find] = useState(query.get("q") || ""),
    [category, filter] = useState(""),
    [sort, order] = useState(customer ? "По сроку" : "По названию");
  const [status, select] = useState(query.get("status") || ""),
    [item, view] = useState(
      products.find((p) => p.id === Number(query.get("id"))),
    );
  const [editing, edit] = useState(false),
    [scan, setScan] = useState(false),
    [error, fail] = useState("");
  function close() {
    view(undefined);
    edit(false);
    fail("");
    if (query.has("id"))
      history.replaceState(null, "", customer ? "#customer" : "#catalog");
  }
  const rows = products
    .filter(
      (p) =>
        (!category || p.category === category) &&
        [p.name, p.gtin, p.producer]
          .join(" ")
          .toLowerCase()
          .includes(search.trim().toLowerCase()),
    )
    .flatMap((p) =>
      p.batches
        .filter((b) =>
          customer
            ? b.offer
            : !status ||
              b.status === status ||
              (status === "Динамическая" && Number(b.offer?.saving) > 0),
        )
        .map((b) => ({ p, b })),
    );
  rows.sort((a, b) =>
    sort === "По названию"
      ? a.p.name.localeCompare(b.p.name, "ru")
      : sort === "По сроку"
        ? a.b.days - b.b.days
        : sort === "По остатку"
          ? b.b.quantity - a.b.quantity
          : Number(a.b.offer?.price ?? Infinity) -
            Number(b.b.offer?.price ?? Infinity),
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
        title={customer ? "Выгодные покупки" : "Каталог товаров"}
        description={
          customer
            ? "В кассе оплачивается базовая цена. Кэшбэк показан для примера."
            : products.length + " товаров · Найдено партий: " + rows.length
        }
      >
        <button
          className="btn primary"
          onClick={() => (customer ? setScan(true) : edit(true))}
        >
          {customer ? (
            <>
              <ScanLine />
              Сканировать
            </>
          ) : (
            <>
              <Plus />
              Добавить товар
            </>
          )}
        </button>
      </Page>
      <section className="filters">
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
        {!customer && (
          <select
            aria-label="Статус"
            value={status}
            onChange={(e) => select(e.target.value)}
          >
            <option value="">Все статусы</option>
            {[
              "В наличии",
              "Истекает",
              "Просрочено",
              "Нет в наличии",
              "Динамическая",
            ].map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        )}
        <select
          aria-label="Сортировка"
          value={sort}
          onChange={(e) => order(e.target.value)}
        >
          {["По названию", "По сроку", "По цене", "По остатку"].map((c) => (
            <option key={c}>{c}</option>
          ))}
        </select>
      </section>
      {!rows.length ? (
        <section>Подходящих партий нет.</section>
      ) : customer ? (
        <div className="cards">
          {rows.map(({ p, b }) => (
            <button
              key={b.id}
              className="card stack"
              onClick={() => view({ ...p, batches: [b] })}
            >
              <div className="between">
                <SymbolBox category={p.category} />
                <span className="badge green">До {dateLabel(b.expires)}</span>
              </div>
              <h2>{p.name}</h2>
              <p>
                {p.producer} · №{b.id}
              </p>
              <div className="between">
                <b>{rub(b.offer!.price, true)} после кэшбэка</b>
                <span>{rub(b.base, true)} на кассе</span>
              </div>
            </button>
          ))}
        </div>
      ) : (
        <section className="no-pad scroll">
          <table>
            <thead>
              <tr>
                {[
                  "Товар",
                  "Партия",
                  "Годен до",
                  "Остаток",
                  "Базовая",
                  "Текущая",
                  "Статус",
                ].map((s) => (
                  <th key={s}>{s}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map(({ p, b }) => (
                <tr
                  key={b.id}
                  onClick={() => view(p)}
                  className="cursor-pointer"
                >
                  <td>
                    <button className="row text-left">
                      <SymbolBox category={p.category} />
                      <span>
                        {p.name}
                        <small>{p.category}</small>
                      </span>
                    </button>
                  </td>
                  <td>№{b.id}</td>
                  <td>{dateLabel(b.expires, "2-digit", true)}</td>
                  <td>{b.quantity} шт.</td>
                  <td>{rub(b.base, true)}</td>
                  <td>{b.offer ? rub(b.offer.price, true) : "—"}</td>
                  <td>
                    <span
                      className={
                        "badge " +
                        (b.status === "Истекает"
                          ? "orange"
                          : b.offer
                            ? "green"
                            : "red")
                      }
                    >
                      {b.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {editing ? (
        <Editor product={item} close={close} />
      ) : (
        item && (
          <Modal title={item.name} close={close}>
            <div className="stack">
              <p>
                Товар №{item.id} · {item.category} · {item.producer} · GTIN{" "}
                {item.gtin}
              </p>
              {item.batches
                .filter((b) => !customer || b.offer)
                .map((b) => (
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
                    {!customer && <p>Закупка {rub(b.cost, true)}</p>}
                    <div className="facts">
                      <div>
                        К оплате<b>{rub(b.base, true)}</b>
                      </div>
                      {b.offer && (
                        <>
                          <div>
                            Кэшбэк<b>{rub(b.offer.saving, true)}</b>
                          </div>
                          <div>
                            Итоговая цена<b>{rub(b.offer.price, true)}</b>
                          </div>
                        </>
                      )}
                    </div>
                    {b.offer && (
                      <p>
                        Осталось дней: {b.days}. {b.offer.explanation}
                      </p>
                    )}
                    {customer && (
                      <p>
                        Пример дополнительной выгоды банка · 2% от базовой цены
                        ({rub(b.bonus!, true)}). Не входит в расчёт, выплат нет.
                      </p>
                    )}
                  </div>
                ))}
              <ErrorBox message={error} />
              {!customer && (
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
              )}
            </div>
          </Modal>
        )
      )}
      {scan && (
        <Modal title="Сканирование" close={() => setScan(false)}>
          <Scanner
            pick={(p) => {
              view(p);
              setScan(false);
            }}
          />
        </Modal>
      )}
    </>
  );
}
