export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}
const errors: Record<number, string> = {
  401: "Нужен вход в кабинет",
  403: "Доступ запрещён",
  404: "Данные не найдены",
  409: "Данные изменились",
  413: "Файл слишком большой",
  415: "Неподдерживаемый формат",
  422: "Проверьте данные",
  429: "Слишком много запросов. Повторите позже",
};
let csrf = "";
export function setToken(token: string) {
  csrf = token;
}
export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const upload = body instanceof FormData;
  const headers = new Headers();
  const token = csrf;
  if (!upload && body !== undefined)
    headers.set("Content-Type", "application/json");
  const admin = !/^(auth\/(me|register|login)|customer)(?:$|[/?])/.test(path);
  if (method !== "GET" && admin && token) headers.set("X-CSRF-Token", token);
  const response = await fetch("/api/v1/" + path, {
    credentials: "same-origin",
    cache: "no-store",
    method,
    headers,
    body: upload ? body : JSON.stringify(body),
  }).catch(() => {
    throw new ApiError(0, "Нет связи с локальным сервером");
  });
  if (!response.ok) {
    if (admin && token && token === csrf && response.status === 401)
      window.dispatchEvent(new Event("session-expired"));
    const detail = (await response.json().catch(() => null))?.detail;
    const hint = errors[response.status] || "Ошибка сервера";
    throw new ApiError(
      response.status,
      typeof detail === "string" && response.status < 500
        ? hint + " · " + detail
        : hint,
    );
  }
  if (
    method !== "GET" &&
    admin &&
    !["auth/logout", "simulate", "imports/preview"].includes(path) &&
    (path !== "scan" || (body as { batch_id?: number })?.batch_id)
  )
    localStorage.setItem("cenotakt-update", String(Date.now()));
  return response.status === 204 ? (undefined as T) : response.json();
}
