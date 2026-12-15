import * as Dialog from "@radix-ui/react-dialog";
import {
  X,
  Milk,
  Croissant,
  Carrot,
  Apple,
  Salad,
  CupSoda,
  Package,
} from "lucide-react";
import type { ReactNode, InputHTMLAttributes } from "react";
export function Modal({
  title,
  close,
  children,
}: {
  title: string;
  close: () => void;
  children: ReactNode;
}) {
  return (
    <Dialog.Root open onOpenChange={(open) => !open && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="modal" aria-describedby={undefined}>
          <div className="between mb-5">
            <Dialog.Title>{title}</Dialog.Title>
            <Dialog.Close className="icon" aria-label="Закрыть">
              <X />
            </Dialog.Close>
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
export function Field({
  label,
  ...props
}: InputHTMLAttributes<HTMLInputElement> & { label: string }) {
  return (
    <label>
      {label}
      <input required {...props} />
    </label>
  );
}
export function Page({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children?: ReactNode;
}) {
  return (
    <div className="between page-title">
      <div>
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {children}
    </div>
  );
}
export function SymbolBox({ category }: { category: string }) {
  const i = [
    "Молочные продукты",
    "Выпечка",
    "Овощи",
    "Фрукты",
    "Готовая еда",
    "Напитки",
  ].indexOf(category);
  const Icon = [Milk, Croissant, Carrot, Apple, Salad, CupSoda][i] || Package;
  return (
    <span
      className={
        "tile " +
        (["blue", "orange", "orange", "red", "green", "violet"][i] || "green")
      }
    >
      <Icon />
    </span>
  );
}
export function ErrorBox({ message }: { message: string }) {
  return message ? (
    <p role="alert" className="error">
      {message}
    </p>
  ) : null;
}
