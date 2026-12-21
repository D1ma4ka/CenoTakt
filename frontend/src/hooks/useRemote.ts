import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../services/api";

// Последний запрос выигрывает даже при быстром переключении периодов.
export function useRemote<T>(path: string, live = false) {
  const [state, set] = useState<{ path: string; data?: T; error?: string }>({
    path,
  });
  const seq = useRef(0);
  const reload = useCallback(async () => {
    const n = ++seq.current;
    try {
      const data = await api<T>(path);
      if (n === seq.current) set({ path, data });
    } catch (e) {
      if (n === seq.current)
        set({
          path,
          error:
            e instanceof ApiError
              ? e.message
              : "Не удалось получить данные. Проверьте соединение с сервером.",
        });
    }
  }, [path]);
  useEffect(() => {
    void reload();
    const refresh = () => {
      if (!document.hidden) void reload();
    };
    const updated = (e: StorageEvent) => {
      if (e.key === "cenotakt-update") void reload();
    };
    let timer: number | undefined;
    if (live) {
      window.addEventListener("focus", refresh);
      window.addEventListener("storage", updated);
      timer = window.setInterval(refresh, 30000);
    }
    return () => {
      seq.current++;
      clearInterval(timer);
      window.removeEventListener("focus", refresh);
      window.removeEventListener("storage", updated);
    };
  }, [live, reload]);
  return {
    data: state.path === path ? state.data : undefined,
    error: state.path === path ? state.error : undefined,
    reload,
  };
}
