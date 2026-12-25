import { test, expect, type Page } from "@playwright/test";
import type { Product, Lot } from "../src/types";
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
      path: "../.tools/integration-shots/" + name + ".png",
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
  const products: Product[] = await (
    await page.request.get("/api/v1/products")
  ).json();
  expect(products).toHaveLength(540);
  const urgent = products
    .flatMap((p) => p.batches)
    .filter((b) => b.reasons.length)
    .sort((a, b) => a.days - b.days || b.quantity - a.quantity);
  const warnings = page.locator(".urgent tbody tr");
  await expect(warnings).toHaveCount(4);
  for (const [index, batch] of urgent.slice(0, 4).entries()) {
    await expect(warnings.nth(index)).toContainText("Партия №" + batch.id);
    for (const reason of batch.reasons)
      await expect(warnings.nth(index)).toContainText(reason);
  }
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
  await expect(
    page.getByRole("button", { name: /Партии Молоко/ }).first(),
  ).toBeVisible();
  await page.getByLabel("Поиск", { exact: true }).fill("02000000000015");
  await page.getByRole("button", { name: /Партии Молоко/ }).click();
  await expect(page.locator(".stock tbody tr")).toHaveCount(3);
  await shot(page, "lots");
  await btn(page, "Нет продаж").click();
  await expect(page.locator(".stock tbody tr")).toHaveCount(2);
  await expect(page.locator(".stock tbody")).toContainText(
    "Нет продаж за 3 дн.",
  );
  await page.getByLabel("Поиск", { exact: true }).fill("");
  await btn(page, "Просрочено").click();
  await expect(page.locator(".stock tbody")).toContainText("Недоступно");
});
test("prepare · прогноз, история, сравнение и суммы на телефоне", async ({
  page,
}) => {
  test.setTimeout(50000);
  await visit(page, "overview");
  const section = page.locator(".forecast-panel");
  await expect(section).toContainText("Демоданные");
  const products: Product[] = await (
    await page.request.get("/api/v1/products")
  ).json();
  const mlp = products.flatMap((p) => p.batches).filter((b) => b.forecast);
  const pace = products
    .flatMap((p) => p.batches)
    .filter((b) => b.risk_forecast);
  expect(mlp.length).toBeGreaterThan(3);
  const money = (s: number) =>
    s.toLocaleString("ru-RU", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }) + " ₽";
  const total =
    mlp.reduce((sum, b) => sum + Math.round(+b.forecast!.profit * 100), 0) /
    100;
  await expect(section.locator(".forecast-metrics strong").nth(2)).toHaveText(
    money(total),
  );
  await expect(section.locator(".interval")).toHaveCount(3);
  const first = await section.locator("a").first().getAttribute("href");
  await btn(page, "Следующие партии").click();
  await expect(section.locator("a").first()).not.toHaveAttribute(
    "href",
    first!,
  );
  await btn(page, "По темпу · " + pace.length).click();
  await expect(section).toContainText(
    "Партий в расчёте " + pace.length + " из",
  );
  await btn(page, "MLP · " + mlp.length).click();
  await expect(section.locator("a").first()).toHaveAttribute("href", first!);
  await shot(page, "stage5-forecast");
  await section.locator("a").first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.locator(".batch-forecast").first()).toBeVisible();
  const focus = [...mlp].sort(
    (a, b) => +b.forecast!.waste - +a.forecast!.waste || a.days - b.days,
  )[0];
  await expect(dialog.locator(".without-cashback").first()).toContainText(
    money(+focus!.forecast!.without_cashback!.profit),
  );
  await dialog.getByText("История рекомендаций").first().click();
  await expect(dialog.locator(".advice-entries")).toContainText("На витрине");
  await shot(page, "stage5-history");
  await visit(page, "analytics");
  const comparison = page.locator(".comparisons");
  await expect(comparison.locator("tbody tr")).toHaveCount(3);
  await expect(comparison).toContainText("949");
  await comparison.scrollIntoViewIfNeeded();
  await shot(page, "stage5-offers");
  await btn(page, "Модели").click();
  await expect(comparison.locator("tbody tr")).toHaveCount(6);
  await expect(comparison).toContainText("76,83%");
  await page.getByLabel("Группа эксперимента").selectOption("high");
  await expect(comparison).toContainText("2 740");
  await page.setViewportSize({ width: 360, height: 800 });
  await expect(comparison).toBeVisible();
  expect(
    await comparison
      .locator(".scroll")
      .evaluate((el) => el.scrollWidth <= el.clientWidth),
  ).toBeTruthy();
  await visit(page, "overview");
  await expect(section).toContainText("Демоданные");
  await section.scrollIntoViewIfNeeded();
  await shot(page, "stage5-mobile");
  await visit(page, "customer");
  const card = page.locator(".buyer-item").first();
  await expect(card).toContainText("На кассе");
  await shot(page, "stage5-buyer");
  const href = await card.getAttribute("href");
  const id = Number(new URLSearchParams(href!.split("?")[1]).get("batch"));
  const lot = products.flatMap((p) => p.batches).find((b) => b.id === id)!;
  await card.click();
  await expect(page.locator(".payment b").first()).toHaveText(money(+lot.base));
  await expect(page.locator(".payment b").last()).toHaveText(
    money(+lot.offer!.saving),
  );
  await expect(page.locator(".ticket-price strong")).toHaveText(
    money(+lot.offer!.price),
  );
  await expect(page.locator(".payment")).toBeInViewport();
  await visit(page, "integrations");
  const docs = page.waitForEvent("popup");
  await page.getByText("Открыть документацию").click();
  const schema = await docs;
  await expect(schema.locator(".swagger-ui")).toContainText(
    "/api/v1/integrations/loyalty/quote",
  );
  await schema.close();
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
  await visit(page, "pricing");
  await page.getByLabel("Предел скидки, %").fill("0");
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "ограничения для всего магазина" }),
  ).toContainText("автоматическом режиме");
  const prompt = page.waitForEvent("dialog");
  const save = btn(page, "Сохранить правила").click();
  const dialog = await prompt;
  const warning = dialog.message();
  await dialog.dismiss();
  await save;
  expect(warning).toContain("Предел кэшбэка 50 → 0 %");
  expect(warning).toContain("Цена на кассе останется прежней");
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
  await page.getByLabel("Поиск", { exact: true }).fill("Тест сохранения");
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
test("prepare · магазины, две поставки, повтор и сканирование на реальном API", async ({
  page,
  browser,
}) => {
  test.setTimeout(90000);
  const files = process.env.CENOTAKT_EXAMPLES!;
  const publicPage = await browser.newPage({
    baseURL: process.env.CENOTAKT_UI_URL,
  });
  const password = process.env.CENOTAKT_TEST_PASSWORD!;
  async function register(name: string) {
    await btn(page, "Зарегистрировать магазин").click();
    await page.getByLabel("Название магазина").fill(name);
    await page.getByLabel("Адрес").fill("Демонстрационная, 1");
    await page.getByLabel("Логин").fill(name);
    await page.getByLabel("Пароль").fill(password);
    await page
      .getByLabel("Ключ приглашения")
      .fill(process.env.CENOTAKT_DEMO_KEY!);
    await btn(page, "Создать магазин").click();
    await expect(page.locator("aside")).toContainText(name);
    await expect(page.locator(".counts strong")).toHaveText([
      "0",
      "0",
      "0",
      "0",
      "0",
    ]);
    return (await (await page.request.get("/api/v1/auth/me")).json()).store
      .slug as string;
  }
  async function overview() {
    const res = await page.request.get("/api/v1/overview");
    expect(res.ok()).toBe(true);
    return res.json();
  }
  async function preview(file: string) {
    const response = page.waitForResponse("**/api/v1/imports/preview");
    await page
      .getByLabel("Накладная", { exact: true })
      .setInputFiles(files + "/" + file);
    return (await response).json();
  }
  async function accept() {
    const response = page.waitForResponse("**/api/v1/imports/confirm");
    await btn(page, "Подтвердить приёмку").click();
    await expect(page.getByRole("status")).toContainText("Приёмка завершена");
    return (await response).json();
  }
  await visit(page, "overview");
  await btn(page, "Выйти").click();
  const slug = await register("NorthTest");
  await page.getByText("Ассортимент", { exact: true }).click();
  await page.getByText("Приёмка").click();
  await page.getByText("Примеры накладных и код упаковки").click();
  for (const filename of [
    "delivery.xlsx",
    "delivery.pdf",
    "next.pdf",
    "sample.png",
  ]) {
    const href = await page
      .getByRole("link", { name: filename })
      .getAttribute("href");
    const sample = await page.request.get(href!);
    expect(sample.ok()).toBe(true);
    expect(await sample.body()).toEqual(
      readFileSync("../docs/p3/backend/examples/" + filename),
    );
  }
  for (const file of ["bad-count.xlsx", "bad-date.pdf"]) {
    expect((await preview(file)).can_commit).toBe(false);
    await expect(btn(page, "Подтвердить приёмку")).toBeDisabled();
  }
  expect((await preview("delivery.xlsx")).can_commit).toBe(true);
  expect((await overview()).counts.units).toBe(0);
  expect(await accept()).toMatchObject({
    created_skus: 1,
    created_batches: 2,
    added_units: 3,
  });
  await expect(page.locator("table")).toHaveCount(0);
  await preview("delivery.pdf");
  await expect(page.getByText("Дубль · пропуск")).toHaveCount(2);
  expect(await accept()).toMatchObject({ added_units: 0, duplicates: 3 });
  expect((await overview()).counts.units).toBe(3);
  await preview("next.pdf");
  expect(await accept()).toMatchObject({ added_units: 1, created_batches: 1 });
  await page.getByText("Обзор", { exact: true }).click();
  await expect(page.locator(".counts strong").nth(1)).toHaveText("4");
  await page.getByText("Ассортимент", { exact: true }).click();
  const link = "/#customer?store=" + slug;
  for (const mode of ["auto", "rules"]) {
    if (mode === "rules") {
      page.once("dialog", (d) => d.accept());
      await btn(page, "Перейти на правила").click();
      await expect(btn(page, "Включить автоматический расчёт")).toBeVisible();
    }
    const state = await overview();
    expect(state.pricing_mode).toBe(mode);
    const batches = state.products[0].batches;
    expect(batches).toHaveLength(3);
    expect(batches[0].expires).not.toBe(batches[1].expires);
    const data = await (
      await publicPage.request.get("/api/v1/customer?store=" + slug)
    ).json();
    expect(Object.keys(data).sort()).toEqual(["example", "offers"]);
    for (const item of data.offers) {
      expect(Object.keys(item).sort()).toEqual([
        "category",
        "days",
        "expires",
        "gtin",
        "id",
        "name",
        "offer",
        "pack",
        "reason",
      ]);
    }
    for (const [lot, serial] of [
      ["A", "DEMO-A"],
      ["B", "DEMO-C"],
    ]) {
      const batch = batches.find((b: { lot: string }) => b.lot === lot);
      await publicPage.goto(link);
      await btn(publicPage, "Сканировать товар").click();
      if (lot === "A")
        await publicPage
          .getByLabel("Изображение")
          .setInputFiles(files + "/sample.png");
      else {
        await publicPage
          .getByLabel("Текст кода")
          .fill("(01)00000000000017(21)" + serial);
        await btn(publicPage, "Показать предложение").click();
      }
      await expect(publicPage.locator(".ticket")).toContainText(
        "Партия №" + batch.id,
      );
      const active = data.offers.find(
        (o: { id: number }) => o.id === batch.id,
      ).offer;
      expect(active).toMatchObject({
        base: batch.base,
        price: batch.offer.price,
        saving: batch.offer.saving,
      });
      const cents = (s: string) => BigInt(s.replace(".", ""));
      expect(cents(active.base) - cents(active.saving)).toBe(
        cents(active.price),
      );
      const rub = (s: string) => s.replace(".", ",") + " ₽";
      await expect(publicPage.locator(".ticket-price strong")).toHaveText(
        rub(active.price),
      );
      await expect(publicPage.locator(".payment b")).toHaveText([
        rub(active.base),
        rub(active.saving),
      ]);
    }
  }
  const original: Product = (await overview()).products[0];
  const { name, producer, category, pack, gtin } = original;
  const headers = {
    "X-CSRF-Token": (await (await page.request.get("/api/v1/auth/me")).json())
      .csrf_token,
  };
  const updated = await page.request.put("/api/v1/products/" + original.id, {
    headers,
    data: {
      name,
      producer,
      category,
      pack,
      gtin,
      batches: original.batches.map(
        ({ id, made, expires, base, cost, quantity, lot }: Lot) => ({
          id,
          made,
          expires: lot === "B" ? made : expires,
          base,
          cost,
          quantity: lot === "A" ? 0 : quantity,
        }),
      ),
    },
  });
  expect(updated.ok()).toBe(true);
  const changed: Product = await updated.json();
  const conflict = changed.batches.find((b) => b.lot === "B")!;
  expect(conflict.offer).toBeNull();
  expect(conflict.recommendation.reasons).toContain("Конфликт маркировки");
  await publicPage.goto(link + "&batch=" + conflict.id);
  // PUT выполнен вне браузера. Для уже открытого URL нет события hashchange.
  await publicPage.reload();
  await expect(publicPage.locator(".unavailable")).toContainText(
    "Конфликт маркировки",
  );
  await expect(publicPage.locator(".payment")).toHaveCount(0);
  for (const [code, reason] of [
    ["DEMO-A", "Нет в наличии"],
    ["DEMO-C", "Срок не совпадает"],
    ["DEMO-D(17)010101", "Срок не совпадает"],
  ]) {
    await publicPage.goto(link);
    await btn(publicPage, "Сканировать товар").click();
    await publicPage
      .getByLabel("Текст кода")
      .fill("(01)00000000000017(21)" + code);
    await btn(publicPage, "Показать предложение").click();
    await expect(publicPage.getByRole("alert")).toContainText(reason);
    await expect(publicPage.locator(".ticket-price")).toHaveCount(0);
    await btn(publicPage, "Закрыть").click();
  }
  await btn(page, "Выйти").click();
  const second = await register("SouthTest");
  expect(second).not.toEqual(slug);
  await btn(page, "Выйти").click();
  await page.getByLabel("Логин").fill("SouthTest");
  await page.getByLabel("Пароль").fill(password);
  await btn(page, "Войти").click();
  await expect(page.locator("aside")).toContainText("SouthTest");
  await expect(page.locator(".counts strong").first()).toHaveText("0");
  expect((await overview()).products).toEqual([]);
  await expect(page.locator("body")).not.toContainText("NorthTest");
  const lost = await publicPage.request.post("/api/v1/customer/scan", {
    data: { store: second, code: "(01)00000000000017(21)DEMO-A" },
  });
  expect((await lost.json()).batch_id).toBeNull();
  await publicPage.close();
});
