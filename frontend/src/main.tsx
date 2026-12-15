import { useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  LayoutDashboard,
  Package,
  SlidersHorizontal,
  FlaskConical,
  ScanLine,
  ShoppingBag,
  ChartNoAxesCombined,
  Plug,
  Settings,
  Moon,
  Sun,
  Search,
  Menu,
  X,
  Database,
  ArrowUpRight,
} from "lucide-react";
import "@fontsource-variable/manrope/index.css";
import "./styles/app.css";
import { api } from "./services/api";
import { Context } from "./hooks/useApp";
import { Dashboard } from "./pages/Dashboard";
import { Catalog } from "./pages/Catalog";
import { Lab } from "./pages/Lab";
import { Scanner } from "./pages/Scanner";
import { Integrations, Preferences } from "./pages/System";
import type { Overview } from "./types";

const pages = [
  ["overview", "Обзор", LayoutDashboard],
  ["catalog", "Каталог", Package],
  ["analytics", "Аналитика", ChartNoAxesCombined],
  ["pricing", "Конструктор", SlidersHorizontal],
  ["simulator", "Симулятор", FlaskConical],
  ["matrix", "Data Matrix", ScanLine],
  ["customer", "Покупатель", ShoppingBag],
  ["integrations", "Интеграции", Plug],
  ["settings", "Настройки", Settings],
] as const;
function App() {
  const [data, setData] = useState<Overview>(),
    [error, setError] = useState(""),
    [msg, notify] = useState("");
  const [route, setRoute] = useState(location.hash.slice(1)),
    [menu, setMenu] = useState(false);
  const [dark, setDark] = useState(localStorage.theme === "dark"),
    [precise, setPrecise] = useState(localStorage.precise === "true");
  const search = useRef<HTMLInputElement>(null);
  const [path, id] = route.split("?");
  async function reload() {
    try {
      setData(await api<Overview>("overview"));
      setError("");
    } catch {
      setError("Нет связи с локальным API. Проверьте запуск сервера.");
    }
  }
  useEffect(() => {
    void reload();
    const navigate = () => {
      setRoute(location.hash.slice(1));
      setMenu(false);
      window.scrollTo(0, 0);
    };
    const key = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        search.current?.focus();
      }
      if (e.key === "Escape") setMenu(false);
    };
    window.addEventListener("hashchange", navigate);
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("hashchange", navigate);
      window.removeEventListener("keydown", key);
    };
  }, []);
  useEffect(() => {
    document.documentElement.dataset.theme = localStorage.theme = dark
      ? "dark"
      : "light";
  }, [dark]);
  useEffect(() => {
    localStorage.precise = String(precise);
  }, [precise]);
  useEffect(() => {
    const t = setTimeout(() => notify(""), 3200);
    return () => clearTimeout(t);
  }, [msg]);
  const theme = () => setDark((v) => !v);
  if (!data)
    return (
      <div className="p-10">
        {error || "Загружаем каталог…"}{" "}
        {error && (
          <button className="btn" onClick={reload}>
            Повторить
          </button>
        )}
      </div>
    );
  const query = new URLSearchParams(id);
  return (
    <Context.Provider
      value={{
        data,
        reload,
        dark,
        theme,
        precise,
        precision: () => setPrecise((v) => !v),
        notify,
      }}
    >
      {menu && (
        <button
          aria-label="Скрыть меню"
          className="overlay mobile"
          onClick={() => setMenu(false)}
        />
      )}
      <aside className={menu ? "open" : ""}>
        <div className="brand">
          <img width="35" src="/mark.svg" alt="" />
          CenoTakt
          <button
            className="icon mobile ml-auto"
            aria-label="Закрыть меню"
            onClick={() => setMenu(false)}
          >
            <X />
          </button>
        </div>
        <nav>
          {pages.map(([key, label, Icon], i) => (
            <div key={key}>
              {[0, 3, 7].includes(i) && (
                <h4>
                  {i === 0 ? "Управление" : i === 3 ? "Инструменты" : "Система"}
                </h4>
              )}
              <a
                className={(path || "overview") === key ? "active" : ""}
                href={"#" + key}
                onClick={() => setMenu(false)}
              >
                <Icon />
                {label}
                {key === "customer" && <ArrowUpRight className="ml-auto" />}
              </a>
            </div>
          ))}
        </nav>
        <div className="local">
          <Database />
          <div>
            Локальная база
            <small>
              <i /> {Object.keys(data.integrations)[1]?.split(" · ")[1]} ·
              v0.1.0
            </small>
          </div>
        </div>
      </aside>
      <div className="shell">
        <header>
          <button
            aria-label="Меню"
            className="icon mobile"
            onClick={() => setMenu(true)}
          >
            <Menu />
          </button>
          <form
            className="global-search"
            onSubmit={(e) => {
              e.preventDefault();
              location.hash =
                "catalog?q=" + encodeURIComponent(search.current!.value);
              search.current!.value = "";
              search.current!.blur();
            }}
          >
            <Search />
            <input
              placeholder="Товар или GTIN"
              ref={search}
              aria-label="Глобальный поиск"
            />
            <kbd>⌘ K</kbd>
          </form>
          <span className="badge demo">
            <i />
            Демо-режим
          </span>
          <button aria-label="Сменить тему" className="icon" onClick={theme}>
            {dark ? <Sun /> : <Moon />}
          </button>
          <a className="avatar" href="#settings" title="Настройки">
            CT
          </a>
        </header>
        <main key={route}>
          {error && (
            <button className="error" onClick={reload}>
              {error} Повторить
            </button>
          )}
          {path === "catalog" || path === "customer" ? (
            <Catalog customer={path === "customer"} query={query} />
          ) : path === "pricing" || path === "simulator" ? (
            <Lab simulator={path === "simulator"} />
          ) : path === "matrix" ? (
            <Scanner />
          ) : path === "integrations" ? (
            <Integrations />
          ) : path === "settings" ? (
            <Preferences />
          ) : (
            <Dashboard analytics={path === "analytics"} />
          )}
        </main>
      </div>
      {msg && (
        <div className="toast" role="status">
          {msg}
        </div>
      )}
    </Context.Provider>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
