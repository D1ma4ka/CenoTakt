import { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { useApp } from "../hooks/useApp";
import { api } from "../services/api";
import { ErrorBox, Field, Modal } from "../components/ui";
import type { Product, Lot, Amount } from "../types";
type Draft = Pick<Lot, "base" | "cost" | "expires" | "made"> & {
  id?: number;
  quantity: Amount;
};
export function Editor({
  product,
  close,
}: {
  product?: Product;
  close: () => void;
}) {
  const { data, reload, notify } = useApp();
  const blank: Draft = {
    base: "",
    cost: "",
    quantity: 1,
    made: data.today,
    expires: data.today,
  };
  const [items, set] = useState<Draft[]>(
    product?.batches.map(({ id, base, cost, quantity, made, expires }) => ({
      id,
      base,
      cost,
      quantity,
      made,
      expires,
    })) || [blank],
  );
  const [error, fail] = useState(""),
    [busy, wait] = useState(false);
  return (
    <Modal
      title={product ? "Редактирование товара" : "Новый товар"}
      close={close}
    >
      <form
        className="stack"
        onSubmit={async (e) => {
          e.preventDefault();
          wait(true);
          try {
            if (
              product &&
              product.batches.some((b) => !items.some((i) => i.id === b.id)) &&
              !confirm("Удалить исключённые партии и их связи с кодами?")
            )
              return;
            await api(
              "products" + (product ? "/" + product.id : ""),
              product ? "PUT" : "POST",
              {
                ...Object.fromEntries(new FormData(e.currentTarget)),
                batches: items,
              },
            );
            await reload();
            close();
            notify("Товар сохранён");
          } catch (e) {
            fail(e instanceof Error ? e.message : "Ошибка запроса");
          } finally {
            wait(false);
          }
        }}
      >
        <div className="grid2">
          <Field label="Название" name="name" defaultValue={product?.name} />
          <Field
            label="Производитель"
            name="producer"
            defaultValue={product?.producer}
          />
          <Field
            label="Категория"
            list="groups"
            name="category"
            defaultValue={product?.category}
          />
          <Field
            label="Объём или вес"
            name="pack"
            placeholder="Например, 250 г"
            maxLength={40}
            required={false}
            defaultValue={product?.pack ?? ""}
          />
          <datalist id="groups">
            {[...new Set(data.products.map((p) => p.category))].map((c) => (
              <option key={c}>{c}</option>
            ))}
          </datalist>
          <Field
            label="GTIN · 14 цифр"
            name="gtin"
            inputMode="numeric"
            pattern="[0-9]{14}"
            defaultValue={product?.gtin}
          />
        </div>
        {items.map((item, i) => (
          <div className="block-box stack" key={i}>
            <div className="between">
              <b>Партия {item.id ? "№" + item.id : "· новая"}</b>
              {items.length > 1 && (
                <button
                  type="button"
                  className="icon"
                  aria-label="Исключить партию"
                  onClick={() => set(items.filter((_, k) => k !== i))}
                >
                  <Trash2 />
                </button>
              )}
            </div>
            <div className="grid2">
              {(
                [
                  ["made", "Дата производства"],
                  ["expires", "Годен до"],
                  ["cost", "Закупочная цена, ₽"],
                  ["base", "Базовая цена, ₽"],
                  ["quantity", "Остаток, шт."],
                ] as const
              ).map(([k, label], j) => (
                <Field
                  key={k}
                  label={label}
                  type={j < 2 ? "date" : "number"}
                  value={item[k]}
                  max={j === 0 ? data.today : undefined}
                  min={
                    j === 1 ? item.made : j === 4 ? 0 : j > 1 ? 0.01 : undefined
                  }
                  step={j === 2 || j === 3 ? 0.01 : 1}
                  onChange={(e) =>
                    set(
                      items.map((row, n) =>
                        n === i ? { ...row, [k]: e.target.value } : row,
                      ),
                    )
                  }
                />
              ))}
            </div>
          </div>
        ))}
        <ErrorBox message={error} />
        <div className="between">
          <button
            className="btn"
            type="button"
            onClick={() => set([...items, blank])}
          >
            <Plus />
            Партия
          </button>
          <button className="btn primary" disabled={busy}>
            Сохранить
          </button>
        </div>
      </form>
    </Modal>
  );
}
