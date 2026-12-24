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
import { useRemote } from "./hooks/useRemote";
import { Store } from "./pages/Store";
import { Customer } from "./pages/Customer";
import "./styles/store.css";
import "./styles/insights.css";
import { Context } from "./hooks/useApp";
import { Dashboard } from "./pages/Dashboard";
import { Catalog } from "./pages/Catalog";
import { Lab } from "./pages/Lab";
import { Scanner } from "./pages/Scanner";
import { Integrations, Preferences } from "./pages/System";
import { Access } from "./pages/Access";
import { Receiving } from "./pages/Receiving";
import type { Overview, Session } from "./types";

const pages = [
  ["overview", "Обзор", LayoutDashboard],
  ["catalog", "Ассортимент", Package],
  ["analytics", "Аналитика", ChartNoAxesCombined],
  ["pricing", "Конструктор", SlidersHorizontal],
  ["simulator", "Симулятор", FlaskConical],
  ["matrix", "Data Matrix", ScanLine],
  ["customer", "Покупатель", ShoppingBag],
  ["integrations", "Интеграции", Plug],
  ["settings", "Настройки", Settings],
] as const;
function App() {
  const [customer, select] = useState(
    location.hash.split("?")[0] === "#customer" ? location.hash : "",
  );
  useEffect(() => {
    const navigate = () => {
      select(location.hash.split("?")[0] === "#customer" ? location.hash : "");
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, []);
  return customer ? (
    <Customer key={customer} />
  ) : (
    <Access>
      {(session, logout) => (
        <Admin key={session.store.id} session={session} logout={logout} />
      )}
    </Access>
  );
}
function Admin({
  session,
  logout,
}: {
  session: Session;
  logout: () => Promise<void>;
}) {
  const storefront =
    "#customer?store=" + encodeURIComponent(session.store.slug);
  const { data, error, reload } = useRemote<Overview>("overview", true);
  const [msg, notify] = useState("");
  const [route, setRoute] = useState(location.hash.slice(1)),
    [menu, setMenu] = useState(false);
  const [dark, setDark] = useState(localStorage.theme === "dark"),
    [precise, setPrecise] = useState(localStorage.precise === "true");
  const search = useRef<HTMLInputElement>(null);
  const [path, id] = route.split("?");
  useEffect(() => {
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
        storefront,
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
                href={key === "customer" ? storefront : "#" + key}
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
            {session.store.name}
            <small>
              {session.login} · {session.store.address}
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
            Демонстрационные данные
          </span>
          <button aria-label="Сменить тему" className="icon" onClick={theme}>
            {dark ? <Sun /> : <Moon />}
          </button>
          <a className="avatar" href="#settings" title="Настройки">
            CT
          </a>
          <button className="link" onClick={logout}>
            Выйти
          </button>
        </header>
        <main key={route}>
          {error && (
            <button className="error" onClick={reload}>
              {error} Повторить
            </button>
          )}
          {path === "receiving" ? (
            <Receiving />
          ) : path === "catalog" ? (
            <Catalog query={query} />
          ) : path === "pricing" || path === "simulator" ? (
            <Lab simulator={path === "simulator"} />
          ) : path === "matrix" ? (
            <Scanner />
          ) : path === "integrations" ? (
            <Integrations />
          ) : path === "settings" ? (
            <Preferences />
          ) : path === "analytics" ? (
            <Dashboard />
          ) : (
            <Store />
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
