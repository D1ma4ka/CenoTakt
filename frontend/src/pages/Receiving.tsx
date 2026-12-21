import { useState, useRef } from "react";
import { FileUp } from "lucide-react";
import { useApp } from "../hooks/useApp";
import { api, ApiError } from "../services/api";
import { Page, ErrorBox } from "../components/ui";

type Row = {
  row: number;
  gtin: string | null;
  name: string | null;
  category: string | null;
  lot: string | null;
  expires: string | null;
  quantity: number | null;
  codes_count: number | null;
  status: "ok" | "duplicate" | "error";
  issues: string[];
};
type Preview = { preview_id: string; rows: Row[]; can_commit: boolean };
type Receipt = {
  import_id: string | number;
  created_skus: number;
  created_batches: number;
  added_units: number;
  duplicates: number;
  replayed: boolean;
};
const examples = import.meta.glob<string>(
  "../../../docs/p3/backend/examples/*.{xlsx,pdf,png}",
  { eager: true, query: "?url&no-inline", import: "default" },
);
const states = { ok: "Готово", duplicate: "Дубль · пропуск", error: "Ошибка" };
export function Receiving() {
  const { reload } = useApp();
  const [preview, set] = useState<Preview>();
  const [result, done] = useState<Receipt>();
  const [fileName, name] = useState("");
  const [busy, wait] = useState("");
  const [error, fail] = useState("");
  const lock = useRef(false);
  async function run(file?: File) {
    if (lock.current || (!file && !preview)) return;
    lock.current = true;
    wait(file ? "Загружаем и проверяем строки…" : "Подтверждаем поставку…");
    fail("");
    try {
      if (file) {
        name(file.name);
        set(undefined);
        done(undefined);
        if (!/\.(xlsx|pdf)$/i.test(file.name))
          throw Error("Выберите XLSX или PDF");
        const body = new FormData();
        body.append("file", file);
        set(await api<Preview>("imports/preview", "POST", body));
      } else {
        const receipt = await api<Receipt>("imports/confirm", "POST", {
          preview_id: preview!.preview_id,
        });
        set(undefined);
        await reload();
        done(receipt);
      }
    } catch (e) {
      if (
        !file &&
        e instanceof ApiError &&
        [404, 409, 410, 422].includes(e.status)
      ) {
        set(undefined);
        fail(e.message + ". Загрузите файл заново.");
      } else if (
        !file &&
        (!(e instanceof ApiError) || !e.status || e.status >= 500)
      ) {
        fail(
          "Не удалось получить подтверждение. Повторите с тем же просмотром, чтобы проверить результат без двойного учёта.",
        );
      } else fail(e instanceof Error ? e.message : "Не удалось проверить файл");
    } finally {
      lock.current = false;
      wait("");
    }
  }
  const valid =
    preview?.can_commit &&
    preview.rows.length > 0 &&
    preview.rows.every((r) => r.status === "ok" || r.status === "duplicate");
  return (
    <>
      <Page title="Приёмка" description="Накладная Excel (.xlsx) или PDF">
        <a href="#catalog" className="btn">
          К ассортименту
        </a>
      </Page>
      <section className="stack">
        <div className="between">
          <div>
            <h2>Проверка накладной</h2>
            <p>
              До подтверждения остатки не меняются. Точные дубли пропускаются.
            </p>
          </div>
          <label className="btn primary">
            <FileUp />
            {fileName ? "Загрузить заново" : "Выбрать файл"}
            <input
              type="file"
              aria-label="Накладная"
              className="sr-only"
              accept=".xlsx,.pdf"
              disabled={!!busy}
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void run(file);
              }}
            />
          </label>
        </div>
        <details>
          <summary className="link">Примеры накладных и код упаковки</summary>
          <p>
            До 5 МБ, только по шаблону. В delivery.xlsx и delivery.pdf одна и та
            же поставка, в next.pdf — новая. В файлах bad-count и bad-date есть
            ошибки. Даты в образцах фиксированы.
          </p>
          <div className="row flex-wrap">
            {Object.entries(examples).map(([path, url]) => (
              <a
                key={path}
                className="link"
                href={url}
                download={path.split("/").pop()}
              >
                {path.split("/").pop()}
              </a>
            ))}
          </div>
        </details>
        {fileName && <b className="break-all">{fileName}</b>}
        {busy && (
          <div role="status">
            {busy} <progress />
          </div>
        )}
        <ErrorBox message={error} />
        {result && (
          <div className="advice" role="status">
            <b>
              {result.replayed ? "Поставка уже учтена" : "Приёмка завершена"}
            </b>
            <p>
              Новых позиций — {result.created_skus} · Партий —{" "}
              {result.created_batches} · Добавлено упаковок —{" "}
              {result.added_units} · Дублей — {result.duplicates}
            </p>
          </div>
        )}
      </section>
      {preview && (
        <section className="no-pad">
          <h2 className="pad">Предпросмотр · строк {preview.rows.length}</h2>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  {[
                    "Строка",
                    "Товар · GTIN",
                    "Категория",
                    "Партия",
                    "Годен до",
                    "Упаковок",
                    "Кодов",
                    "Проверка",
                  ].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {preview.rows.map((r, i) => (
                  <tr key={i}>
                    <td>{r.row}</td>
                    <td>
                      {r.name ?? "—"}
                      <small>{r.gtin}</small>
                    </td>
                    {[
                      r.category,
                      r.lot,
                      r.expires,
                      r.quantity,
                      r.codes_count,
                    ].map((v, j) => (
                      <td key={j}>{v ?? "—"}</td>
                    ))}
                    <td>
                      <span
                        className={
                          "badge " +
                          (r.status === "ok"
                            ? "green"
                            : r.status === "error"
                              ? "red"
                              : "orange")
                        }
                      >
                        {states[r.status]}
                      </span>
                      <small className="whitespace-normal min-w-44">
                        {r.issues.join(" · ")}
                      </small>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="between pad">
            <p>
              {valid
                ? "Сверьте партии и количество перед подтверждением."
                : "Проверьте строки, исправьте файл и загрузите заново."}
            </p>
            <button
              className="btn primary"
              disabled={!valid || !!busy}
              onClick={() => run()}
            >
              Подтвердить приёмку
            </button>
          </div>
        </section>
      )}
    </>
  );
}
