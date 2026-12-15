import { useEffect, useRef, useState } from "react";
import { Camera, ImageUp, ScanLine } from "lucide-react";
import { useApp, dateLabel } from "../hooks/useApp";
import { api } from "../services/api";
import { Page, ErrorBox, Field } from "../components/ui";
import type { Product, Scan } from "../types";

function Preview() {
  const [pic, setPic] = useState(""),
    [stream, setStream] = useState<MediaStream>(),
    [error, fail] = useState("");
  const video = useRef<HTMLVideoElement>(null);
  const request = useRef(0);
  useEffect(
    () => () => {
      request.current++;
    },
    [],
  );
  useEffect(() => {
    if (video.current && stream) video.current.srcObject = stream;
    return () => {
      stream?.getTracks().forEach((t) => t.stop());
      if (pic) URL.revokeObjectURL(pic);
    };
  }, [stream, pic]);
  async function camera() {
    fail("");
    setPic("");
    if (stream) {
      setStream(undefined);
      return;
    }
    const id = ++request.current;
    try {
      const source = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "environment" },
      });
      if (id === request.current) setStream(source);
      else source.getTracks().forEach((t) => t.stop());
    } catch {
      fail("Нет доступа к камере. Используйте ручной ввод.");
    }
  }
  return (
    <section className="stack">
      <h2>Сканирование · демо</h2>
      <div className="preview">
        {stream ? (
          <video autoPlay playsInline muted ref={video} />
        ) : pic ? (
          <img src={pic} alt="Загруженное изображение" />
        ) : (
          <ScanLine size={68} />
        )}
      </div>
      <div className="row flex-wrap">
        <button className="btn" onClick={camera}>
          <Camera />
          {stream ? "Остановить" : "Камера"}
        </button>
        <label className="btn">
          <ImageUp />
          Изображение
          <input
            className="sr-only"
            type="file"
            accept="image/png,image/jpeg,image/webp"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (!file) return;
              request.current++;
              setStream(undefined);
              fail("");
              if (
                !["image/png", "image/jpeg", "image/webp"].includes(file.type)
              ) {
                fail("Выберите PNG, JPEG или WebP");
                return;
              }
              setPic(URL.createObjectURL(file));
            }}
          />
        </label>
      </div>
      <ErrorBox message={error} />
      <p>
        Только локальный предпросмотр. Декодер не подключён. Для разбора введите
        текст кода.
      </p>
    </section>
  );
}
export function Scanner({ pick }: { pick?: (p: Product) => void }) {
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
      {!pick && (
        <Page
          title="Data Matrix"
          description="Демонстрационный разбор маркировки без внешних запросов"
        />
      )}
      <div className={pick ? "stack" : "pair"}>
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
              {!pick && product && !available.length && (
                <p>Срок в коде не совпадает с партией.</p>
              )}
              {result.batch_id && <b>Связан с партией №{result.batch_id}</b>}
              {product &&
                (pick ? (
                  available.some((b) => b.offer) ? (
                    <button
                      className="btn"
                      onClick={() => pick({ ...product, batches: available })}
                    >
                      Показать товар
                    </button>
                  ) : (
                    <p>Нет доступных партий</p>
                  )
                ) : (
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
                  ))
                ))}
            </div>
          )}
          <p>
            Срок годности (17)ГГММДД необязателен. Себестоимость берётся только
            из каталога.
          </p>
        </section>
        <Preview />
      </div>
    </>
  );
}
