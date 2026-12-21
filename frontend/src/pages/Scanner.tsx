import { useState } from "react";
import { Preview } from "../components/Preview";
import { useApp, dateLabel } from "../hooks/useApp";
import { api } from "../services/api";
import { Page, ErrorBox, Field } from "../components/ui";
import type { Scan } from "../types";

export function Scanner() {
  const {
    data: { products },
    reload,
  } = useApp();
  const [code, set] = useState(""),
    [result, display] = useState<Scan>(),
    [error, fail] = useState("");
  const product = products.find((p) => p.id === result?.product_id);
  const available =
    product?.batches.filter(
      (b) =>
        (!result?.batch_id || result.batch_id === b.id) &&
        (!result?.mark.expiry || result.mark.expiry === b.expires),
    ) ?? [];
  async function check(batch_id?: number) {
    fail("");
    try {
      display(await api<Scan>("scan", "POST", { code, batch_id }));
      if (batch_id) await reload();
    } catch (e) {
      fail(e instanceof Error ? e.message : "Ошибка запроса");
    }
  }
  function input(s: string) {
    set(s);
    display(undefined);
    fail("");
  }
  return (
    <>
      {
        <Page
          title="Data Matrix"
          description="Демонстрационный разбор маркировки без внешних запросов"
        />
      }
      <div className="pair">
        <section className="stack">
          <h2>Ручной ввод</h2>
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              void check();
            }}
          >
            <Field
              label="Текст кода"
              value={code}
              onChange={(e) => input(e.target.value)}
              placeholder="(01)GTIN(21)Серия"
            />
            <div className="row flex-wrap">
              <button className="btn primary">Разобрать</button>
              {products[0] && (
                <button
                  type="button"
                  className="btn"
                  onClick={() =>
                    input("(01)" + products[0].gtin + "(21)DEMO01")
                  }
                >
                  Пример кода
                </button>
              )}
            </div>
          </form>
          <ErrorBox message={error} />
          {result && (
            <div className="block-box stack">
              <h3>{product?.name || "Товар не найден"}</h3>
              <div>GTIN · {result.mark.gtin}</div>
              <div>Серия · {result.mark.serial}</div>
              <div>Срок в коде · {result.mark.expiry || "Не указан"}</div>
              {product && (result.conflict || !available.length) && (
                <p>Срок в коде не совпадает с партией.</p>
              )}
              {result.batch_id && <b>Связан с партией №{result.batch_id}</b>}
              {product &&
                !result.conflict &&
                !result.batch_id &&
                available.map((b) => (
                  <button
                    key={b.id}
                    className="btn"
                    onClick={() => check(b.id)}
                  >
                    Связать с №{b.id} · до{" "}
                    {dateLabel(b.expires, "2-digit", true)}
                  </button>
                ))}
            </div>
          )}
          <p>
            Срок годности (17)ГГММДД необязателен. Себестоимость берётся только
            из каталога.
          </p>
        </section>
        <Preview onCode={input} reset={() => input("")} />
      </div>
    </>
  );
}
