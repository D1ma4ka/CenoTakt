import { test, expect, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
test.skip(
  process.env.CENOTAKT_TEST !== "1",
  "Только через scripts/check.py на изолированной базе",
);
test.use({
  baseURL: "http://localhost:5173",
  channel: "chrome",
  viewport: { width: 1440, height: 960 },
});
const issues: string[] = [];
test.beforeEach(({ page }) => {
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
    await page.screenshot({ path: "../docs/screenshots/" + name + ".png" });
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
test("prepare · симуляция, CSV и правила", async ({ page, request }) => {
  const before = await (await request.get("/api/v1/products")).json();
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
  expect(await (await request.get("/api/v1/products")).json()).toEqual(before);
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
test("verify · удаление и подтверждённый сброс", async ({ page, request }) => {
  await visit(page, "catalog");
  await page.getByText("Тест сохранения").first().click();
  page.once("dialog", (d) => d.accept());
  await btn(page, "Удалить").click();
  await expect(page.getByText("Тест сохранения")).toHaveCount(0);
  await visit(page, "settings");
  page.once("dialog", (d) => d.dismiss());
  await btn(page, "Сбросить демобазу").click();
  expect(
    (await (await request.get("/api/v1/overview")).json()).scenarios,
  ).toHaveLength(3);
  page.once("dialog", (d) => d.accept());
  await btn(page, "Сбросить демобазу").click();
  await expect(
    page.getByText("Демонстрационные данные восстановлены"),
  ).toBeVisible();
  expect(
    (await (await request.get("/api/v1/overview")).json()).scenarios,
  ).toHaveLength(2);
});
test("prepare · локальная документация API", async ({ page }) => {
  const external: string[] = [];
  page.on("request", (request) => {
    if (
      !request.url().startsWith("http://localhost:8000/") &&
      !request.url().startsWith("data:")
    )
      external.push(request.url());
  });
  await page.goto("http://localhost:8000/docs");
  await expect(
    page.getByText("/api/v1/simulate", { exact: true }),
  ).toBeVisible();
  expect(external).toEqual([]);
});
