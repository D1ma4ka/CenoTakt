import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { api, ApiError, setToken } from "../services/api";
import { Field, ErrorBox } from "../components/ui";
import type { Session } from "../types";

export function Access({
  children,
}: {
  children: (session: Session, logout: () => Promise<void>) => ReactNode;
}) {
  const [session, set] = useState<Session>();
  const [register, switchMode] = useState(false);
  const [error, fail] = useState("");
  const [busy, wait] = useState(true);
  const version = useRef(0);
  function change(next?: Session, message = "") {
    version.current++;
    setToken(next?.csrf_token ?? "");
    set(next);
    fail(message);
    wait(false);
    switchMode(false);
  }
  useEffect(() => {
    document.documentElement.dataset.theme = localStorage.theme || "light";
    const n = version.current;
    api<Session>("auth/me")
      .then((s) => {
        if (n === version.current) change(s);
      })
      .catch((e) => {
        if (n === version.current)
          change(undefined, e.status === 401 ? "" : e.message);
      });
    const expired = () => change(undefined, "Сессия истекла. Войдите снова.");
    const sync = (e: StorageEvent) => {
      if (e.key === "cenotakt-session") location.reload();
    };
    window.addEventListener("session-expired", expired);
    window.addEventListener("storage", sync);
    return () => {
      version.current++;
      setToken("");
      window.removeEventListener("session-expired", expired);
      window.removeEventListener("storage", sync);
    };
  }, []);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (busy) return;
    const n = version.current;
    const form = e.currentTarget;
    const body = Object.fromEntries(new FormData(form));
    form
      .querySelectorAll<HTMLInputElement>("input[type=password]")
      .forEach((i) => (i.value = ""));
    wait(true);
    fail("");
    try {
      const result = await api<Session>(
        register ? "auth/register" : "auth/login",
        "POST",
        body,
      );
      localStorage.setItem("cenotakt-session", String(Date.now()));
      if (n === version.current) change(result);
    } catch (e) {
      if (n === version.current) {
        fail(e instanceof ApiError ? e.message : "Не удалось открыть кабинет");
        wait(false);
      }
    }
  }
  async function logout() {
    if (busy) return;
    wait(true);
    try {
      await api("auth/logout", "POST");
      change();
      location.hash = "overview";
      localStorage.setItem("cenotakt-session", String(Date.now()));
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 401))
        window.alert("Выход не подтверждён. Повторите попытку.");
    } finally {
      wait(false);
    }
  }
  if (session) return children(session, logout);
  return (
    <main className="access">
      <div className="brand">
        <img width="35" src="/mark.svg" alt="" />
        CenoTakt
      </div>
      <section className="stack">
        <h1>{register ? "Регистрация магазина" : "Вход в кабинет"}</h1>
        <form
          className="stack"
          key={String(register)}
          onSubmit={submit}
          autoComplete="off"
        >
          {register && (
            <>
              <Field label="Название магазина" name="store_name" />
              <Field label="Адрес" name="address" />
            </>
          )}
          <Field label="Логин" name="login" autoCapitalize="none" />
          <Field
            label="Пароль"
            type="password"
            name="password"
            minLength={register ? 8 : 1}
            placeholder={register ? "От 8 символов" : undefined}
            autoComplete="off"
          />
          {register && (
            <Field
              label="Ключ приглашения"
              type="password"
              name="registration_key"
              autoComplete="off"
            />
          )}
          <ErrorBox message={error} />
          <button className="btn primary" disabled={busy}>
            {busy ? "Проверяем…" : register ? "Создать магазин" : "Войти"}
          </button>
        </form>
        <button
          className="link"
          disabled={busy}
          onClick={() => {
            switchMode(!register);
            fail("");
          }}
        >
          {register ? "Уже есть кабинет · Войти" : "Зарегистрировать магазин"}
        </button>
      </section>
      <a className="link" href="#customer">
        Демовитрина покупателя →
      </a>
    </main>
  );
}
