export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
): Promise<T> {
  const response = await fetch("/api/v1/" + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).catch(() => {
    throw Error("Нет связи с локальным сервером");
  });
  if (!response.ok)
    throw Error(
      (await response.json().catch(() => ({}))).detail ||
        "Сервер недоступен. Проверьте запуск API.",
    );
  const linking =
    path === "scan" &&
    Boolean((body as { batch_id?: number } | undefined)?.batch_id);
  if (
    method !== "GET" &&
    (linking || (path !== "scan" && path !== "simulate"))
  ) {
    localStorage.setItem("cenotakt-update", String(Date.now()));
  }
  return response.json();
}
