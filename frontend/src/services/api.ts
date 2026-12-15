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
  return response.json();
}
