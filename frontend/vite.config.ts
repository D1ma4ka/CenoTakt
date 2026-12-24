import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
const env = loadEnv("test", ".", "CENOTAKT_");
const target =
  env.CENOTAKT_TEST === "1" &&
  /^http:\/\/127\.0\.0\.1:\d+$/.test(env.CENOTAKT_API_URL)
    ? env.CENOTAKT_API_URL
    : "http://127.0.0.1:8000";
export default defineConfig({
  plugins: [react(), tailwind()],
  build: {
    rollupOptions: { output: { manualChunks: { charts: ["recharts"] } } },
  },
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": target,
      "/docs": target,
      "/swagger": target,
      "/openapi.json": target,
    },
  },
});
