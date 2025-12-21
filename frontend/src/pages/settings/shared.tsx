import type { ReactNode } from "react";
import { ApiError } from "../../api/client";
import { Icon, buttonCls, errorMessage, inputBase, type IconName } from "../../ui";

export const SECTIONS: { id: string; title: string; icon: IconName }[] = [
  { id: "business", title: "Business", icon: "building" },
  { id: "services", title: "Services", icon: "layers" },
  { id: "counters", title: "Counters", icon: "monitor" },
  { id: "staff", title: "Staff", icon: "users" },
  { id: "queue", title: "Queue and join link", icon: "qr" },
];

export function Card({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  const meta = SECTIONS.find((s) => s.title === title);
  return (
    <section id={meta?.id} aria-label={title} className="scroll-mt-24 rounded-[28px] border border-surface bg-surface p-6 shadow-card sm:p-7">
      <h2 className="flex items-center gap-3 text-lg font-bold">
        {meta && (
          <span className="grid h-9 w-9 place-items-center rounded-xl bg-primary-soft text-primary">
            <Icon name={meta.icon} className="h-5 w-5" />
          </span>
        )}
        {title}
      </h2>
      {description && <p className="mb-5 mt-1.5 text-sm text-muted">{description}</p>}
      {!description && <div className="mb-5" />}
      {children}
    </section>
  );
}

export const inputCls = `${inputBase} h-11 w-full`; // callers may swap w-full for w-auto
export const btnPrimary = buttonCls("primary", "md");
export const btnSecondary = buttonCls("secondary", "md");

export function LabeledInput({ id, label, ...props }: { id: string; label: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <div className="min-w-0">
      <label htmlFor={id} className="mb-1.5 block text-sm font-semibold text-ink">
        {label}
      </label>
      <input id={id} className={inputCls} {...props} />
    </div>
  );
}

export function apiMessage(e: unknown, map: Record<string, string> = {}): string {
  return errorMessage(e instanceof ApiError ? e.detail : undefined, map);
}
