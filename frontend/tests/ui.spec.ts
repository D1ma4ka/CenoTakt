import { test, expect, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";
import type { Product, Mode } from "../src/types";

const session = {
  store: { id: 1, name: "Зелёный луг", address: "Демо", slug: "lug" },
  login: "demo",
  csrf_token: randomUUID(),
};
const product: Product = {
  id: 1,
  name: "Молоко",
  pack: "1 л",
  producer: "Луг",
  category: "Молочные продукты",
  gtin: "02000000000015",
  batches: [
    {
      id: 1,
      base: "100.00",
      cost: "42.00",
      made: "2026-12-01",
      expires: "2026-12-21",
      days: 0,
      status: "Истекает",
      quantity: 7,
      percent: "35.00",
      sold: 0,
      risk: 7,
      bonus: null,
      reasons: ["Скоро истекает срок"],
      offer: { price: "65.00", saving: "35.00", explanation: "Расчёт" },
      recommendation: {
        model: "demo v1",
        status: "ok",
        price: "65.00",
        saving: "35.00",
        reasons: ["До конца дня"],
      },
    },
  ],
};
const btn = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
async function cabinet(page: Page, login = true) {
  const state = { login, mode: "auto" as Mode, products: [product] };
  await page.route("**/api/v1/**", async (route) => {
    const req = route.request();
    const path = req.url().split("/api/v1/")[1];
    if (["auth/register", "auth/login"].includes(path)) {
      state.login = true;
      return route.fulfill({
        status: path.endsWith("register") ? 201 : 200,
        json: session,
      });
    }
    if (!state.login) return route.fulfill({ status: 401, json: {} });
    if (req.method() !== "GET")
      expect(req.headers()["x-csrf-token"]).toBe(session.csrf_token);
    if (path === "auth/me") return route.fulfill({ json: session });
    if (path === "auth/logout") {
      state.login = false;
      return route.fulfill({ status: 204 });
    }
    if (path === "pricing/mode") {
      state.mode = req.postDataJSON().pricing_mode;
      return route.fulfill({ json: { pricing_mode: state.mode } });
    }
    if (path === "overview")
      return route.fulfill({
        json: {
          today: "2026-12-21",
          observation: 3,
          soon: 3,
          pricing_mode: state.mode,
          products: state.products,
          counts: {
            skus: state.products.length,
            units: 7,
            batches: 1,
            expiring_batches: 1,
            expired_batches: 0,
          },
        },
      });
    if (path.startsWith("store/report"))
      return route.fulfill({ body: "null", contentType: "application/json" });
    return route.abort();
  });
  return state;
}
test("Регистрация, выход, повторный вход и истечение сессии", async ({
  page,
}) => {
  const state = await cabinet(page, false);
  await page.goto("/#overview");
  await btn(page, "Зарегистрировать магазин").click();
  for (const field of await page.locator("form input").all())
    await field.fill(randomUUID());
  await btn(page, "Создать магазин").click();
  await expect(page.locator(".counts strong")).toHaveText([
    "1",
    "7",
    "1",
    "1",
    "0",
  ]);
  await btn(page, "Выйти").click();
  await expect(page.locator("aside")).toHaveCount(0);
  for (const field of await page.locator("form input").all())
    await field.fill(randomUUID());
  await btn(page, "Войти").click();
  await expect(page.locator("aside")).toContainText("Зелёный луг");
  state.login = false;
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(page.getByRole("alert")).toContainText("Сессия истекла");
  await expect(page.locator(".stock-card")).toHaveCount(0);
});
test("Фильтры, переходы и подтверждение режима", async ({ page }) => {
  const state = await cabinet(page);
  await page.goto("/#overview");
  await page.locator(".counts a").filter({ hasText: "Скоро истекает" }).click();
  await expect(btn(page, "Скоро истекает срок")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.locator(".offer-link")).toHaveAttribute(
    "href",
    "#customer?store=lug&batch=1",
  );
  await btn(page, "Перейти на правила").click();
  expect(state.mode).toBe("auto");
  page.once("dialog", (d) => d.accept());
  await btn(page, "Перейти на правила").click();
  await page.locator("summary").click();
  await expect(page.locator(".advice")).toContainText(
    "Предварительная рекомендация",
  );
  await page.getByLabel("Поиск", { exact: true }).fill("мол");
  await page.getByText("Обзор", { exact: true }).click();
  await page.goBack();
  await expect(page.getByLabel("Поиск", { exact: true })).toHaveValue("мол");
});
test("У 520 позиций ограничено число строк", async ({ page }) => {
  const state = await cabinet(page);
  state.products = Array.from({ length: 520 }, (_, id) => ({
    ...product,
    id,
    name: "Позиция " + id,
  }));
  await page.goto("/#catalog");
  await expect(page.locator(".group-row")).toHaveCount(40);
  await btn(page, "Далее").click();
  await page.getByLabel("Поиск", { exact: true }).fill("Позиция 519");
  await expect(page.locator(".group-row")).toHaveCount(1);
});
test("Проверка строк, дубли, повтор подтверждения после обрыва", async ({
  page,
}) => {
  const state = await cabinet(page);
  let previews = 0,
    commits = 0;
  const row = {
    row: 2,
    name: "Молоко",
    gtin: product.gtin,
    category: product.category,
    expires: "2026-12-24",
    lot: "Л-1",
    quantity: 7,
    codes_count: 7,
  };
  await page.route("**/api/v1/imports/*", async (route) => {
    const req = route.request();
    expect(req.headers()["x-csrf-token"]).toBe(session.csrf_token);
    if (req.url().endsWith("preview")) {
      expect(req.headers()["content-type"]).toContain("multipart/form-data");
      expect(req.postDataBuffer()?.toString()).toContain('name="file"');
      previews++;
      const invalid = previews === 1;
      return route.fulfill({
        json: {
          preview_id: String(previews),
          can_commit: !invalid,
          rows: [
            {
              ...row,
              status: invalid ? "error" : "ok",
              issues: invalid ? ["Неверный срок"] : [],
            },
            { ...row, row: 3, status: "duplicate", issues: ["Повтор партии"] },
          ],
        },
      });
    }
    expect(req.postDataJSON()).toEqual({ preview_id: "2" });
    commits++;
    if (commits === 1) {
      state.products.push({ ...product, id: 2, name: "Кефир" });
      return route.abort();
    }
    return route.fulfill({
      json: {
        import_id: 7,
        created_skus: 1,
        created_batches: 1,
        added_units: 7,
        duplicates: 1,
        replayed: true,
      },
    });
  });
  await page.goto("/#catalog");
  await page.getByText("Приёмка").click();
  const upload = page.getByLabel("Накладная", { exact: true });
  const confirm = btn(page, "Подтвердить приёмку");
  await upload.setInputFiles({
    name: "test.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("synthetic"),
  });
  await expect(page.getByText("Неверный срок")).toBeVisible();
  await expect(confirm).toBeDisabled();
  await upload.setInputFiles({
    name: "test.xlsx",
    mimeType:
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    buffer: Buffer.from("synthetic"),
  });
  await expect(confirm).toBeEnabled();
  await expect(page.getByText("Повтор партии")).toBeVisible();
  expect(commits).toBe(0);
  await confirm.click();
  await expect(page.getByRole("alert")).toContainText("Повторите");
  await confirm.click();
  await expect(page.getByRole("status")).toContainText("уже учтена");
  await expect(confirm).toHaveCount(0);
  await page.getByText("К ассортименту").click();
  await expect(page.locator(".stock")).toContainText("Кефир");
  expect(commits).toBe(2);
});
