import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
test.skip(
  process.env.CENOTAKT_TEST !== "1",
  "Только через scripts/check.py на изолированной базе",
);
const apiUrl = process.env.CENOTAKT_API_URL!;
test.use({
  baseURL: process.env.CENOTAKT_UI_URL,
  ...(process.env.CHROMIUM_PATH
    ? { launchOptions: { executablePath: process.env.CHROMIUM_PATH } }
    : { channel: "chrome" }),
  viewport: { width: 1440, height: 960 },
});
const issues: string[] = [];
test.beforeEach(async ({ page }) => {
  await page
    .context()
    .addCookies(JSON.parse(process.env.CENOTAKT_TEST_COOKIES!));
  issues.length = 0;
  page.on("pageerror", (e) => issues.push(e.message));
  page.on("console", (m) => {
    if (["warning", "error"].includes(m.type())) issues.push(m.text());
  });
});
test.afterEach(() => expect(issues).toEqual([]));
async function visit(page: Page, key: string) {
  await page.goto("/#" + key);
  await expect(page.locator("main h1")).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(380);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
    key,
  ).toBeTruthy();
}
const btn = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
async function shot(page: Page, name: string) {
  if (process.env.SCREENSHOTS)
    await page.screenshot({
      path: "../docs/store-screenshots/" + name + ".png",
      fullPage: name === "overview",
    });
}
test("prepare · разделы, тёмная тема и мобильный экран", async ({ page }) => {
  test.setTimeout(80000);
  const routes = [
    "overview",
    "analytics",
    "catalog",
    "pricing",
    "simulator",
    "matrix",
    "customer",
    "integrations",
    "settings",
  ];
  for (const key of routes) {
    await visit(page, key);
    if (["pricing", "simulator"].includes(key))
      await expect(page.getByText("Оценка результата")).toBeVisible();
    await shot(page, key);
  }
  await visit(page, "overview");
  await btn(page, "Сменить тему").click();
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.waitForTimeout(600);
  await shot(page, "dark");
  await btn(page, "Сменить тему").click();
  await page.setViewportSize({ width: 820, height: 980 });
  await visit(page, "analytics");
  await page.setViewportSize({ width: 390, height: 844 });
  for (const key of routes) {
    await visit(page, key);
    if (["customer", "overview"].includes(key))
      await shot(page, key + "-mobile");
  }
  await btn(page, "Меню").click();
  await page.getByText("Покупатель", { exact: true }).click();
  await page.locator(".card").first().click();
  await expect(page.getByText("К оплате").first()).toBeVisible();
  await shot(page, "offer-mobile");
});
test("prepare · остатки, предупреждения и интервалы отчёта", async ({
  page,
}) => {
  await visit(page, "overview");
  await expect(
    page.getByText("Предложения рассчитываются автоматически"),
  ).toBeVisible();
  await expect(page.locator(".urgent tbody tr").first()).toContainText(
    "Нет продаж",
  );
  const total = await page.locator(".finance .facts b").first().innerText();
  await btn(page, "По месяцам").click();
  await expect(page.locator(".finance .facts b").first()).toHaveText(total);
  await page.getByText("Детализация по месяцам").click();
  const months = await (
    await page.request.get("/api/v1/store/report?days=90&group=month")
  ).json();
  await expect(page.locator(".ledger-grid tbody tr")).toHaveCount(
    months.series.length,
  );

  await page.getByLabel("Период отчёта").selectOption("30");
  await expect(page.locator(".finance .facts b").first()).not.toHaveText(total);
  await visit(page, "catalog");
  await page.getByLabel("Поиск", { exact: true }).fill("Молоко");
  await page.getByRole("button", { name: /Партии Молоко/ }).click();
  await expect(page.locator(".stock tbody tr")).toHaveCount(3);
  await shot(page, "lots");
  await btn(page, "Нет продаж").click();
  await expect(page.locator(".stock tbody tr")).toHaveCount(2);
  await page.getByLabel("Поиск", { exact: true }).fill("");
  await btn(page, "Просрочено").click();
  await expect(page.locator(".stock tbody")).toContainText("Недоступно");
});
test("prepare · создание и изменение", async ({ page }) => {
  await visit(page, "catalog");
  await btn(page, "Добавить товар").click();
  for (const [label, value] of Object.entries({
    Название: "Новый сыр",
    Производитель: "Луг",
    Категория: "Демо",
    "GTIN · 14 цифр": "00000000000017",
    "Закупочная цена, ₽": "75",
    "Базовая цена, ₽": "100",
  })) {
    await page
      .getByRole("dialog")
      .getByLabel(label, { exact: true })
      .fill(value);
  }
  await btn(page, "Сохранить").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByLabel("Поиск", { exact: true }).fill("Новый сыр");
  await page.getByText("Новый сыр").first().click();
  await btn(page, "Изменить").click();
  await page.getByLabel("Название", { exact: true }).fill("Тест сохранения");
  await btn(page, "Сохранить").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByLabel("Поиск", { exact: true }).fill("Тест сохранения");
  await expect(page.getByText("Тест сохранения")).toBeVisible();
});
test("prepare · симуляция, CSV и правила", async ({ page }) => {
  const before = await (await page.request.get("/api/v1/products")).json();
  await visit(page, "simulator");
  await page.getByLabel("Начальная цена, ₽").fill("200");
  await page.getByLabel("Осталось дней").fill("5");
  await page.getByLabel("Модель 1").selectOption("percent");
  await page.getByLabel("Скидка, %", { exact: true }).fill("25");
  await btn(page, "Запустить").click();
  await expect(
    page.getByText("150,00 ₽", { exact: true }).first(),
  ).toBeVisible();
  const download = page.waitForEvent("download");
  await btn(page, "CSV").click();
  const content = readFileSync(await (await download).path(), "utf8");
  expect(content.split("\r\n\r\n")[0].split("\n")).toHaveLength(7);
  expect(content).toContain("Выручка");
  expect(content).toContain("150");
  await btn(page, "Сохранить сценарий A").click();
  await page.getByLabel("Название сценария").fill("Проверка CSV");
  await btn(page, "Сохранить").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(await (await page.request.get("/api/v1/products")).json()).toEqual(
    before,
  );
  await visit(page, "catalog");
  page.once("dialog", (d) => d.accept());
  await btn(page, "Перейти на правила").click();
  await expect(btn(page, "Включить автоматический расчёт")).toBeVisible();
  await visit(page, "pricing");
  await page.getByLabel("Модель 1").selectOption("percent");
  page.once("dialog", (d) => d.accept());
  await btn(page, "Применить к каталогу").click();
  await expect(page.getByText("Правила применены")).toBeVisible();
});
test("prepare · разбор и связь маркировки", async ({ page }) => {
  await visit(page, "matrix");
  await btn(page, "Пример кода").click();
  await btn(page, "Разобрать").click();
  await page.getByText(/Связать с №1 ·/).click();
  await expect(page.getByText("Связан с партией №1")).toBeVisible();
});
test("verify · удаление и подтверждённый сброс", async ({ page }) => {
  await visit(page, "catalog");
  await page.getByText("Тест сохранения").first().click();
  page.once("dialog", (d) => d.accept());
  await btn(page, "Удалить").click();
  await expect(page.getByText("Тест сохранения")).toHaveCount(0);
  await visit(page, "settings");
  page.once("dialog", (d) => d.dismiss());
  await btn(page, "Сбросить демобазу").click();
  expect(
    (await (await page.request.get("/api/v1/overview")).json()).scenarios,
  ).toHaveLength(3);
  page.once("dialog", (d) => d.accept());
  await btn(page, "Сбросить демобазу").click();
  await expect(
    page.getByText("Демонстрационные данные восстановлены"),
  ).toBeVisible();
  expect(
    (await (await page.request.get("/api/v1/overview")).json()).scenarios,
  ).toHaveLength(2);
});
test("prepare · локальная документация API", async ({ page }) => {
  const external: string[] = [];
  page.on("request", (request) => {
    if (
      !request.url().startsWith(apiUrl + "/") &&
      !request.url().startsWith("data:")
    )
      external.push(request.url());
  });
  await page.goto(apiUrl + "/docs");
  await expect(
    page.getByText("/api/v1/simulate", { exact: true }),
  ).toBeVisible();
  expect(external).toEqual([]);
});
test("prepare · покупателю только подтверждённая партия", async ({ page }) => {
  const requests: string[] = [];
  page.on("request", (r) => requests.push(r.url()));
  await page.setViewportSize({ width: 390, height: 844 });
  await visit(page, "customer");
  await expect(page.locator("aside")).toHaveCount(0);
  await btn(page, "Сканировать товар").click();
  await page.getByLabel("Текст кода").fill("(01)02000000000015(21)UNKNOWN");
  await btn(page, "Показать предложение").click();
  await expect(page.getByRole("alert")).toContainText(
    /не связан|Связь с партией не найдена/,
  );
  await btn(page, "Пример кода").click();
  await expect(page.locator(".ticket")).toContainText("Партия №1");
  await expect(page.getByText(/Экономия/)).toBeInViewport();
  await expect(page.getByText(/Годен до/)).toBeInViewport();
  await expect(page.getByText(/К оплате на кассе/)).toBeInViewport();
  await expect(page.locator(".ticket")).not.toContainText("Закупка");
  await page.getByText("Все товары").click();
  const code = "(01)02000000000015(21)SECOND";
  expect(
    (
      await page.request.post("/api/v1/scan", {
        headers: { "X-CSRF-Token": process.env.CENOTAKT_TEST_CSRF! },
        data: { code, batch_id: 2 },
      })
    ).ok(),
  ).toBeTruthy();
  await btn(page, "Сканировать товар").click();
  await page.getByLabel("Текст кода").fill(code);
  await btn(page, "Показать предложение").click();
  await expect(page.locator(".ticket")).toContainText("Партия №2");
  expect(requests.some((r) => r.endsWith("/api/v1/overview"))).toBeFalsy();
  await visit(page, "customer?batch=109");
  await expect(page.locator(".unavailable")).toContainText("истёк");
  await expect(page.locator(".ticket-price")).toHaveCount(0);
});
test("prepare · общая цена и остаток между вкладками", async ({
  page,
  context,
}) => {
  const buyer = await context.newPage();
  await visit(buyer, "customer?batch=1");
  await visit(page, "catalog?id=1");
  await btn(page, "Изменить").click();
  const quantity = page.getByLabel("Остаток, шт.").first();
  const original = await quantity.inputValue();
  await quantity.fill("0");
  await btn(page, "Сохранить").click();
  await expect(buyer.locator(".unavailable")).toHaveText("Нет в наличии");
  await expect(buyer.locator(".payment")).toHaveCount(0);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page).toHaveURL(/#catalog$/);
  await visit(page, "catalog?id=1");
  await btn(page, "Изменить").click();
  await quantity.fill(original);
  await page.getByLabel("Базовая цена, ₽").first().fill("200");
  await btn(page, "Сохранить").click();
  await expect(buyer.locator(".ticket-price strong")).toHaveText("170,00 ₽");
  await buyer.close();
});
test("prepare · ошибка загрузки и отсутствие истории", async ({ page }) => {
  await page.route("**/store/report?*", (route) =>
    route.fulfill({ json: null }),
  );
  await visit(page, "overview");
  await expect(
    page.getByText("Недостаточно данных за выбранный период"),
  ).toBeVisible();
  await page.route("**/api/v1/customer", (route) =>
    route.fulfill({ contentType: "application/json", body: "invalid" }),
  );
  await page.goto("/#customer");
  await expect(page.getByRole("alert")).toContainText(
    "Не удалось получить данные",
  );
  await expect(page.locator(".buyer-item")).toHaveCount(0);
});
test("prepare · неподтверждённая дата и неизвестный срок", async ({ page }) => {
  await visit(page, "customer");
  await btn(page, "Сканировать товар").click();
  await page
    .getByLabel("Текст кода")
    .fill("(01)02000000000015(21)SHOW01(17)010101");
  await btn(page, "Показать предложение").click();
  await expect(page.getByRole("alert")).toContainText("не совпадает");
  await expect(page.locator(".ticket-price")).toHaveCount(0);
  await page.route("**/api/v1/customer", async (route) => {
    const d = await (await route.fetch()).json();
    d.offers[0].expires = null;
    d.offers[0].days = null;
    await route.fulfill({ json: d });
  });
  await page.goto("/#customer?batch=1");
  await page.reload();
  await expect(page.locator(".unavailable")).toHaveText(
    "Срок годности неизвестен",
  );
  await expect(page.locator(".payment")).toHaveCount(0);
  await expect(page.locator(".ticket-price")).toHaveCount(0);
});
