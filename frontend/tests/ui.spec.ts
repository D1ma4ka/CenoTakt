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

const offer = {
  id: 1,
  name: product.name,
  pack: product.pack,
  category: product.category,
  gtin: product.gtin,
  days: 0,
  expires: "2026-12-21",
  reason: null,
  offer: {
    base: "100.00",
    price: "65.00",
    saving: "35.00",
    percent: "35.00",
    bonus: "2.00",
  },
};
async function shop(page: Page) {
  const requests: string[] = [];
  await page.route("**/api/v1/**", (route) => {
    const path = route.request().url().split("/api/v1/")[1];
    requests.push(path);
    if (path === "customer?store=missing")
      return route.fulfill({
        status: 404,
        json: { detail: "Магазин не найден" },
      });
    if (path === "customer/scan") {
      const { code } = route.request().postDataJSON();
      return route.fulfill({
        json:
          code === "unknown"
            ? { batch_id: null, reason: "Нет связи с партией" }
            : { batch_id: 1, reason: null },
      });
    }
    if (path.startsWith("customer"))
      return route.fulfill({
        json: { offers: [offer], example: "(01)02000000000015(21)SHOW01" },
      });
    return route.abort();
  });
  return requests;
}
test("Локальный Data Matrix из PNG сохраняет GS и магазин", async ({
  page,
}) => {
  const requests = await shop(page);
  const external: string[] = [];
  page.on("request", (r) => {
    if (!r.url().startsWith("http://127.0.0.1:")) external.push(r.url());
  });
  await page.goto("/#customer?store=lug");
  await btn(page, "Сканировать товар").click();
  const scan = page.waitForRequest("**/customer/scan", { timeout: 10000 });
  await page.getByLabel("Изображение").setInputFiles("tests/matrix.png");
  expect((await scan).postDataJSON()).toEqual({
    store: "lug",
    code: "010200000000001521SHOW01\x1d17261221",
  });
  await expect(page).toHaveURL(/#customer\?store=lug&batch=1$/);
  await expect(page.locator(".ticket-price strong")).toHaveText("65,00 ₽");
  await expect(page.locator(".payment b")).toHaveText(["100,00 ₽", "35,00 ₽"]);
  expect(external).toEqual([]);
  expect(
    requests.every((p) => p === "customer/scan" || p === "customer?store=lug"),
  ).toBeTruthy();
  await page.goto("/#customer?store=missing&batch=1");
  await expect(page.getByRole("alert")).toContainText("Магазин не найден");
  await expect(page.locator(".ticket")).toHaveCount(0);
});
test("Повторный ввод, отказ камеры и неизвестная партия", async ({ page }) => {
  await shop(page);
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      throw new Error();
    };
  });
  await page.goto("/#customer?batch=1");
  await page.getByText("Все товары").click();
  await btn(page, "Сканировать товар").click();
  await btn(page, "Камера").click();
  await expect(page.getByText(/Нет доступа к камере/)).toBeVisible();
  await expect(page.locator(".ticket")).toHaveCount(0);
  await page.getByLabel("Текст кода").fill("unknown");
  await btn(page, "Показать предложение").click();
  await expect(page.getByText("Нет связи с партией")).toBeVisible();
  await expect(page.locator(".payment")).toHaveCount(0);
  await btn(page, "Пример кода").click();
  await expect(page.locator(".ticket")).toContainText("Партия №1");
  await page.goto("/#customer?batch=777");
  await expect(page.getByText("Партия не найдена")).toBeVisible();
  await expect(page.locator(".ticket-price")).toHaveCount(0);
});
for (const theme of ["light", "dark"])
  test("Экран и телефон · " + theme, async ({ page }) => {
    const state = await cabinet(page);
    state.products = [structuredClone(product)];
    state.products[0].batches[0].risk_forecast = {
      sales: "0.00",
      sales_p10: "0.00",
      sales_p90: "0.00",
      waste: "7.00",
      cashback: "0.00",
      profit: "-294.00",
      without_cashback: { sales: "0.00", profit: "-294.00" },
    };
    state.mode = "rules";
    await page.route("**/api/v1/customer*", (route) =>
      route.fulfill({ json: { offers: [offer], example: null } }),
    );
    await page.addInitScript((t) => (localStorage.theme = t), theme);
    for (const width of [1440, 360, 390, 430]) {
      await page.setViewportSize({ width, height: width > 500 ? 960 : 844 });
      for (const key of [
        "overview",
        "catalog",
        "receiving",
        "customer",
        "customer?batch=1",
      ]) {
        await page.goto("/#" + key);
        await expect(page.locator("main h1")).toBeVisible();
        await page.evaluate(() => document.fonts.ready);
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        expect(
          await page.evaluate(
            () => document.documentElement.scrollWidth <= innerWidth,
          ),
          key + width,
        ).toBe(true);
        if (key === "overview") {
          await expect(page.locator(".forecast-panel")).toContainText(
            "предварительным рекомендациям",
          );
          await expect(page.locator(".forecast-metrics")).toContainText(
            "-294,00 ₽",
          );
          await expect(btn(page, "MLP · 0")).toBeDisabled();
          await expect(btn(page, "По темпу · 1")).toHaveAttribute(
            "aria-pressed",
            "true",
          );
          await expect(page.locator(".forecast-range")).toContainText(
            "0–0 шт.",
          );
        }
        if (key.startsWith("customer")) {
          await expect(page.locator("aside")).toHaveCount(0);
          expect(
            await page
              .locator(".customer")
              .evaluate((e) => e.scrollWidth <= e.clientWidth),
          ).toBe(true);
          expect((await page.locator(".customer").boundingBox())?.width).toBe(
            width > 500 ? 390 : width,
          );
        }
        if (process.env.UI_SHOTS) {
          await page.waitForTimeout(300);
          await page.screenshot({
            path:
              process.env.UI_SHOTS +
              "/" +
              theme +
              "-" +
              width +
              "-" +
              key.replace("?batch=1", "-offer") +
              ".png",
          });
        }
      }
    }
  });
test("Синтетический видеопоток декодируется и останавливается", async ({
  page,
}) => {
  await shop(page);
  await page.goto("/#customer");
  await page.evaluate(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 320;
      const ctx = canvas.getContext("2d")!;
      const image = new Image();
      image.src = "/tests/matrix.png";
      await image.decode();
      const stream = canvas.captureStream(10);
      const track = stream.getVideoTracks()[0];
      const timer = setInterval(() => {
        ctx.fillStyle = "white";
        ctx.fillRect(0, 0, 320, 320);
        ctx.drawImage(image, 50, 50);
        if (track.readyState === "ended") {
          document.body.dataset.stopped = "yes";
          clearInterval(timer);
        }
      }, 100);
      return stream;
    };
  });
  await btn(page, "Сканировать товар").click();
  await btn(page, "Камера").click();
  await expect(page.locator(".ticket-price strong")).toHaveText("65,00 ₽");
  await expect(page.locator("body")).toHaveAttribute("data-stopped", "yes");
});
test("Ошибка регистрации очищает пароль и приглашение, ответы 403 и 429 видны", async ({
  page,
}) => {
  await cabinet(page, false);
  let status = 403;
  await page.route("**/auth/register", (route) =>
    route.fulfill({ status, json: { detail: "Попробуйте ещё раз" } }),
  );
  await page.goto("/#overview");
  await btn(page, "Зарегистрировать магазин").click();
  for (const field of await page.locator("form input").all())
    await field.fill(randomUUID());
  await btn(page, "Создать магазин").click();
  await expect(page.getByRole("alert")).toContainText("Доступ запрещён");
  for (const field of await page.locator('input[type="password"]').all()) {
    await expect(field).toHaveValue("");
    await field.fill(randomUUID());
  }
  status = 429;
  await btn(page, "Создать магазин").click();
  await expect(page.getByRole("alert")).toContainText("Слишком много запросов");
  await expect(page.locator("aside")).toHaveCount(0);
});
test("Устаревший просмотр требует новой проверки", async ({ page }) => {
  await cabinet(page);
  await page.route("**/imports/preview", (r) =>
    r.fulfill({
      json: {
        preview_id: "old",
        can_commit: true,
        rows: [{ row: 2, status: "ok", issues: [] }],
      },
    }),
  );
  await page.route("**/imports/confirm", (r) =>
    r.fulfill({ status: 409, json: { detail: "Нужен новый предпросмотр" } }),
  );
  await page.goto("/#receiving");
  await page
    .getByLabel("Накладная", { exact: true })
    .setInputFiles({
      name: "old.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from("synthetic"),
    });
  await btn(page, "Подтвердить приёмку").click();
  await expect(page.getByRole("alert")).toContainText("Загрузите файл заново");
  await expect(btn(page, "Подтвердить приёмку")).toHaveCount(0);
});
