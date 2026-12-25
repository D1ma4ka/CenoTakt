import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

const documentHtml = readFileSync(
  new URL("../../docs/v2/acceptance/CenoTakt-2.0.html", import.meta.url),
  "utf8",
);
test.use({
  launchOptions: { executablePath: process.env.CHROMIUM_PATH },
  offline: true,
});

for (const [width, height] of [
  [1366, 800],
  [1024, 768],
  [360, 800],
]) {
  test(
    "Автономный показ без сетевых обращений, ширина " + width,
    async ({ page }) => {
      const errors: string[] = [];
      page.on("pageerror", (e) => errors.push(e.message));
      page.on("request", (r) => {
        if (/^https?:/.test(r.url())) errors.push(r.url());
      });
      await page.setViewportSize({ width, height });
      await page.setContent(documentHtml);
      await page.evaluate(() => document.fonts.ready);
      expect(
        await page.evaluate(() =>
          Array.from(document.images)
            .filter((img) => img.hasAttribute("src"))
            .every((img) => img.naturalWidth > 0),
        ),
      ).toBe(true);
      for (let i = 0; i < 4; i++) {
        await page.locator("nav button").nth(i).click();
        await expect(page.locator("main section").nth(i)).toBeVisible();
        if (i === 1) {
          for (const button of await page.locator("#views button").all()) {
            await button.click();
            await page.locator(".screen").click();
            await expect(page.locator("dialog")).toBeVisible();
            await page.keyboard.press("Escape");
          }
        }
        if (i === 2) {
          for (const shift of [false, true]) {
            await page.locator("#traffic button").nth(Number(shift)).click();
            for (const ref of ["base", "discount15", "stock", "morning"]) {
              await page.selectOption("#base", ref);
              await expect(page.locator(".ref")).toHaveCount(1);
              await expect(page.locator("tbody tr")).toHaveCount(5);
              if (ref === "morning") {
                await expect(page.locator("#gain")).toHaveText(
                  shift ? "+9 313,95 ₽" : "+2 535,50 ₽",
                );
              }
              if (ref === "stock") {
                await expect(page.locator("#gain")).toHaveText(
                  shift ? "+2 450,23 ₽" : "-1 220,98 ₽",
                );
                await expect(page.locator("#waste-label")).toHaveText(
                  shift ? "Рост списаний" : "Сокращение списаний",
                );
                await expect(page.locator("#waste")).toHaveText(
                  shift ? "7,200 шт." : "1,225 шт.",
                );
              }
            }
          }
        }
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBeLessThanOrEqual(width);
      }
      await expect(page.locator(".modelcard strong")).toHaveText("76,83%");
      await page.locator("#next").click();
      await expect(page.locator("h1")).toBeVisible();
      expect(errors).toEqual([]);
    },
  );
}
