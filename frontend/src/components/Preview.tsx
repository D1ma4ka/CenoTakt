import { useEffect, useRef, useState } from "react";
import { Camera, ImageUp, ScanLine } from "lucide-react";
import { ErrorBox } from "./ui";

export function Preview({
  onCode,
  reset,
}: {
  onCode: (value: string) => void;
  reset: () => void;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const request = useRef(0);
  const timer = useRef<number>(0);
  const [live, show] = useState(false);
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  function stop() {
    request.current++;
    clearTimeout(timer.current);
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = null;
  }
  useEffect(() => stop, []);
  async function start(file?: File) {
    stop();
    const id = request.current;
    fail("");
    reset();
    show(false);
    wait(false);
    if (live && !file) return;
    const current = () => id === request.current;
    function finish(code?: string, message = "") {
      if (!current()) return;
      stop();
      show(false);
      wait(false);
      if (code) onCode(code);
      else fail(message || "Код Data Matrix не найден. Попробуйте ещё раз.");
    }
    wait(true);
    if (!file) {
      try {
        const source = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: "environment" },
        });
        if (!current()) {
          source.getTracks().forEach((t) => t.stop());
          return;
        }
        stream.current = source;
        show(true);
        video.current!.srcObject = source;
        await video.current!.play();
        source.getVideoTracks()[0].onended = () =>
          finish(undefined, "Камера отключена.");
      } catch {
        finish(undefined, "Нет доступа к камере. Используйте ручной ввод.");
        return;
      }
    }
    try {
      if (
        file &&
        (!["image/png", "image/jpeg", "image/webp"].includes(file.type) ||
          file.size > 12 * 1024 * 1024)
      ) {
        finish(undefined, "Выберите PNG, JPEG или WebP до 12 МБ.");
        return;
      }
      const { decode } = await import("../services/decode");
      if (!current()) return;
      if (file) {
        finish(await decode(file));
        return;
      }
      const canvas = document.createElement("canvas");
      const ctx = canvas.getContext("2d", { willReadFrequently: true })!;
      const end = Date.now() + 30000;
      async function frame() {
        if (!current()) return;
        try {
          const v = video.current!;
          canvas.width = v.videoWidth;
          canvas.height = v.videoHeight;
          ctx.drawImage(v, 0, 0);
          const code = await decode(
            ctx.getImageData(0, 0, canvas.width, canvas.height),
          );
          if (!current()) return;
          if (code || Date.now() > end) finish(code);
          else timer.current = window.setTimeout(frame, 250);
        } catch (e) {
          reject(e);
        }
      }
      void frame();
    } catch (e) {
      reject(e);
    }
    function reject(e: unknown) {
      finish(
        undefined,
        e instanceof Error && e.message.startsWith("В кадре")
          ? e.message
          : "Не удалось прочитать изображение. Введите код вручную.",
      );
    }
  }
  return (
    <section className="stack">
      <h2>Data Matrix</h2>
      <div className="preview">
        <video hidden={!live} playsInline muted ref={video} />
        {!live && <ScanLine size={68} />}
      </div>
      <div className="row flex-wrap">
        <button
          className="btn"
          onClick={() => start()}
          disabled={busy && !live}
        >
          <Camera />
          {live ? "Остановить" : "Камера"}
        </button>
        <label className="btn">
          <ImageUp />
          Изображение
          <input
            className="sr-only"
            type="file"
            accept="image/png,image/jpeg,image/webp"
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (f) void start(f);
            }}
          />
        </label>
      </div>
      <ErrorBox message={error} />
      <p role="status">
        {busy
          ? "Ищем код…"
          : "Распознавание на устройстве. Сервер получает только текст кода."}
      </p>
    </section>
  );
}
