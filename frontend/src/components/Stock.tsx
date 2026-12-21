import { useApp, dateLabel, rubles } from "../hooks/useApp";
import type { Lot, Product } from "../types";

export function units(p: Product) {
  return p.batches.reduce((n, b) => n + b.quantity, 0);
}
export function daysLeft(days: number) {
  if (days < 0) return "Срок истёк";
  if (!days) return "До конца дня";
  const noun = new Intl.PluralRules("ru").select(days);
  return days + (noun === "one" ? " день" : noun === "few" ? " дня" : " дней");
}
export function saving(b: Lot) {
  return b.offer
    ? rubles(b.offer.saving) +
        " · " +
        Number(b.percent).toLocaleString("ru") +
        "%"
    : "—";
}
export function Expiration({ b }: { b: Lot }) {
  return (
    <>
      <b>{dateLabel(b.expires, "2-digit", true)}</b>
      <small>{daysLeft(b.days)}</small>
    </>
  );
}
export function Offer({ b }: { b: Lot }) {
  const { storefront } = useApp();
  return b.offer ? (
    <a className="offer-link" href={storefront + "&batch=" + b.id}>
      <b>{rubles(b.offer.price)}</b>
      <small>{+b.offer.saving ? "Экономия " + saving(b) : "Без кэшбэка"}</small>
    </a>
  ) : (
    <span>Недоступно</span>
  );
}
