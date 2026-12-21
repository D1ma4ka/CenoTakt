import { defineConfig } from "@playwright/test";
const port = Number(process.env.CENOTAKT_UI_PORT || 15173);
const baseURL = "http://127.0.0.1:" + port;
export default defineConfig({
  testDir: "./tests",
  testMatch: "ui.spec.ts",
  webServer: { command: "npm run dev -- --port " + port, url: baseURL },
  use: {
    baseURL,
    launchOptions: { executablePath: process.env.CHROMIUM_PATH },
  },
});
