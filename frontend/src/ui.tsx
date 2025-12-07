import type { InputHTMLAttributes, ReactNode, SelectHTMLAttributes } from "react";
import ThemeToggle from "./theme/ThemeToggle";

/* ---------- icons (Lucide paths, inline so there is no extra dependency) ---------- */

const PATHS = {
  chart: <><path d="M3 3v18h18" /><path d="M18 17V9" /><path d="M13 17V5" /><path d="M8 17v-3" /></>,
  clock: <><circle cx="12" cy="12" r="10" /><path d="M12 6v6l4 2" /></>,
  users: <><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><path d="M22 21v-2a4 4 0 0 0-3-3.87" /><path d="M16 3.13a4 4 0 0 1 0 7.75" /></>,
  check: <path d="M20 6 9 17l-5-5" />,
  bell: <><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" /><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" /></>,
  arrowRight: <><path d="M5 12h14" /><path d="m12 5 7 7-7 7" /></>,
  building: <><rect x="4" y="2" width="16" height="20" rx="2" /><path d="M9 22v-4h6v4" /><path d="M8 6h.01M12 6h.01M16 6h.01M8 10h.01M12 10h.01M16 10h.01M8 14h.01M12 14h.01M16 14h.01" /></>,
  layers: <><path d="m12 2 10 5-10 5L2 7z" /><path d="m2 17 10 5 10-5" /><path d="m2 12 10 5 10-5" /></>,
  monitor: <><rect x="2" y="3" width="20" height="14" rx="2" /><path d="M8 21h8M12 17v4" /></>,
  qr: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><path d="M14 14h3v3h-3zM20 14v.01M14 20h.01M17 20h4v-3" /></>,
  logout: <><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" /><path d="m16 17 5-5-5-5" /><path d="M21 12H9" /></>,
  alert: <><circle cx="12" cy="12" r="10" /><path d="M12 8v4M12 16h.01" /></>,
  sliders: <path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6" />,
  grid: <><rect x="3" y="3" width="7" height="9" rx="1" /><rect x="14" y="3" width="7" height="5" rx="1" /><rect x="14" y="12" width="7" height="9" rx="1" /><rect x="3" y="16" width="7" height="5" rx="1" /></>,
  pause: <><rect x="6" y="4" width="4" height="16" rx="1" /><rect x="14" y="4" width="4" height="16" rx="1" /></>,
  play: <path d="m6 3 14 9-14 9z" />,
  x: <path d="M18 6 6 18M6 6l12 12" />,
  recall: <><path d="M3 12a9 9 0 1 0 3-6.7L3 8" /><path d="M3 3v5h5" /></>,
  skip: <><path d="m5 4 10 8-10 8z" /><path d="M19 5v14" /></>,
  userX: <><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" /><circle cx="9" cy="7" r="4" /><path d="m17 8 5 5M22 8l-5 5" /></>,
  download: <><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" /><path d="m7 10 5 5 5-5" /><path d="M12 15V3" /></>,
  power: <><path d="M12 2v10" /><path d="M18.4 6.6a9 9 0 1 1-12.77.04" /></>,
  pencil: <><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z" /></>,
  plus: <path d="M12 5v14M5 12h14" />,
  sun: <><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" /></>,
  moon: <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" />,
  link: <><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71" /><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71" /></>,
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name, className = "h-5 w-5" }: { name: IconName; className?: string }) {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`shrink-0 ${className}`}
    >
      {PATHS[name]}
    </svg>
  );
}

/** Brand mark: three bars shortening toward the front of the line. */
export function Logo({ tone = "dark", compact = false }: { tone?: "dark" | "light"; compact?: boolean }) {
  return (
    <span className="inline-flex items-center gap-2.5">
      <span aria-hidden="true" className="grid h-8 w-8 place-items-center rounded-xl bg-primary shadow-sm">
        <svg viewBox="0 0 24 24" className="h-4 w-4 text-on-primary" fill="currentColor">
          <rect x="3" y="4" width="18" height="3.5" rx="1.75" />
          <rect x="3" y="10.25" width="13" height="3.5" rx="1.75" />
          <rect x="3" y="16.5" width="7" height="3.5" rx="1.75" />
        </svg>
      </span>
      <span className={`text-lg font-bold tracking-tight ${tone === "light" ? "text-white" : "text-ink"} ${compact ? "sr-only sm:not-sr-only" : ""}`}>QueueLess</span>
    </span>
  );
}

/* ---------- buttons ---------- */

type Variant = "primary" | "secondary" | "ghost" | "danger" | "success";
type Size = "md" | "lg" | "xl";

const VARIANTS: Record<Variant, string> = {
  primary: "bg-ink text-on-primary shadow-sm hover:bg-slate-800",
  success: "bg-emerald-600 text-on-primary shadow-sm hover:bg-emerald-700",
  secondary: "border border-line bg-surface text-ink hover:border-slate-300 hover:bg-canvas",
  ghost: "text-muted hover:bg-canvas hover:text-ink",
  danger: "border border-red-200 bg-surface text-red-700 hover:bg-red-50",
};
const SIZES: Record<Size, string> = {
  md: "min-h-11 gap-2 rounded-full px-5 text-base",
  lg: "min-h-12 gap-2 rounded-full px-6 text-lg",
  xl: "min-h-16 gap-3 rounded-full px-8 text-xl",
};

export function buttonCls(variant: Variant = "primary", size: Size = "md", extra = ""): string {
  return `inline-flex cursor-pointer select-none items-center justify-center whitespace-nowrap font-semibold transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-50 ${VARIANTS[variant]} ${SIZES[size]} ${extra}`;
}

export function Spinner() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5 animate-spin" fill="none">
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

export function SubmitButton({ busy, children }: { busy: boolean; children: ReactNode }) {
  return (
    <button type="submit" disabled={busy} className={buttonCls("primary", "lg", "w-full")}>
      {children}
    </button>
  );
}

/* ---------- layout ---------- */

/** Centered single-column page for sign-in and customer screens. */
export function Shell({
  title,
  subtitle,
  eyebrow,
  banner,
  children,
}: {
  title: string;
  subtitle?: string;
  eyebrow?: ReactNode;
  /** Full-width strip above the page (the demo banner on sandbox pages). */
  banner?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="relative min-h-screen overflow-hidden">
      {banner && <div className="relative z-10">{banner}</div>}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(120%_70%_at_50%_0%,rgb(var(--color-primary)/0.16),transparent_60%),linear-gradient(180deg,rgb(var(--color-primary-soft)),rgb(var(--color-canvas))_55%)]"
      />
      <main className="relative mx-auto flex min-h-screen w-full max-w-md flex-col px-4 pb-10 pt-8 sm:pt-14">
        <div className="relative mb-8 flex justify-center">
          <Logo />
          <ThemeToggle className="absolute -right-1 top-1/2 min-h-10 -translate-y-1/2" />
        </div>
        <div className="animate-fade-up rounded-[28px] border border-surface/70 bg-surface/90 p-6 shadow-lift backdrop-blur sm:p-8">
          {eyebrow && <div className="mb-3">{eyebrow}</div>}
          <h1 className="text-balance text-[1.75rem] font-extrabold leading-tight tracking-[-0.03em] sm:text-[2rem]">{title}</h1>
          {subtitle && <p className="mt-1.5 text-base text-muted sm:text-lg">{subtitle}</p>}
          <div className="mt-6">{children}</div>
        </div>
      </main>
    </div>
  );
}

export function Badge({ tone = "neutral", children, dot }: { tone?: "neutral" | "green" | "amber" | "blue" | "red"; children: ReactNode; dot?: boolean }) {
  const tones = {
    neutral: "bg-canvas text-slate-700",
    green: "bg-emerald-50 text-emerald-800 ring-emerald-600/20",
    amber: "bg-amber-50 text-amber-900 ring-amber-600/20",
    blue: "bg-primary-soft text-primary-ink ring-primary/20",
    red: "bg-red-50 text-red-800 ring-red-600/20",
  };
  const dots = { neutral: "bg-slate-400", green: "bg-emerald-500", amber: "bg-amber-500", blue: "bg-primary", red: "bg-red-500" };
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 text-sm font-semibold ring-1 ring-inset ring-transparent ${tones[tone]}`}>
      {dot && <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${dots[tone]}`} />}
      {children}
    </span>
  );
}

/* ---------- forms ---------- */

export const inputBase =
  "block rounded-2xl border border-line bg-canvas/60 px-4 text-base text-ink transition-colors placeholder:text-slate-400 hover:border-slate-300 focus:bg-surface focus:border-primary focus:outline-none focus:ring-4 focus:ring-primary/15 aria-[invalid=true]:border-red-500";

export function Field({ label, error, hint, id, ...props }: { label: string; error?: string; hint?: string } & InputHTMLAttributes<HTMLInputElement> & { id: string }) {
  const describedBy = [error && `${id}-error`, hint && `${id}-hint`].filter(Boolean).join(" ") || undefined;
  return (
    <div className="mb-4">
      <label htmlFor={id} className="mb-1.5 block text-sm font-semibold text-ink">
        {label}
      </label>
      <input id={id} aria-invalid={error ? true : undefined} aria-describedby={describedBy} className={`${inputBase} h-12 w-full`} {...props} />
      {hint && !error && (
        <p id={`${id}-hint`} className="mt-1.5 text-sm text-muted">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="mt-1.5 text-sm text-red-700">
          {error}
        </p>
      )}
    </div>
  );
}

export function SelectField({ label, id, children, ...props }: { label: string; id: string; children: ReactNode } & SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <div className="mb-4">
      <label htmlFor={id} className="mb-1.5 block text-sm font-semibold text-ink">
        {label}
      </label>
      <select id={id} className={`${inputBase} h-12 w-full cursor-pointer`} {...props}>
        {children}
      </select>
    </div>
  );
}

export function FormError({ children }: { children?: ReactNode }) {
  if (!children) return null;
  return (
    <p role="alert" className="mb-4 flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm font-medium text-red-800">
      <Icon name="alert" className="mt-px h-5 w-5 text-red-600" />
      <span>{children}</span>
    </p>
  );
}

export function errorMessage(detail: unknown, map: Record<string, string>): string {
  if (typeof detail === "string" && map[detail]) return map[detail];
  if (Array.isArray(detail)) return "Please check the highlighted fields and try again.";
  return "Something went wrong. Please try again.";
}
