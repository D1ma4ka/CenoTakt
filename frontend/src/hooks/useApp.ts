import { createContext, useContext } from "react";
import type { Overview } from "../types";
export const Context = createContext<{
  data: Overview;
  storefront: string;
  reload: () => Promise<void>;
  dark: boolean;
  theme: () => void;
  precise: boolean;
  precision: () => void;
  notify: (msg: string) => void;
} | null>(null);
export function useApp() {
  return useContext(Context)!;
}
export function useRub() {
  const { precise } = useApp();
  return (value: string | number, full = precise) => rubles(value, full);
}
export function rubles(value: string | number, full = true) {
  return (
    Number(value).toLocaleString("ru-RU", {
      minimumFractionDigits: full ? 2 : 0,
      maximumFractionDigits: full ? 2 : 0,
    }) + " ₽"
  );
}
export function dateLabel(
  iso: string,
  month: "long" | "short" | "2-digit" = "short",
  year = false,
) {
  return new Date(iso + "T12:00:00")
    .toLocaleDateString("ru", {
      month,
      day: "numeric",
      year: year ? "numeric" : undefined,
    })
    .replace(" г.", "")
    .replace(/\.$/, "");
}
