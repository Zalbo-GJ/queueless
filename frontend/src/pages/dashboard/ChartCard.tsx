import { useId, type ReactNode } from "react";

export default function ChartCard({
  title,
  caption,
  legend,
  empty,
  children,
}: {
  title: string;
  caption?: string;
  legend?: ReactNode;
  empty: boolean;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <figure aria-labelledby={id} className="rounded-[28px] border border-surface bg-surface p-5 shadow-card">
      <h2 id={id} className="text-base font-semibold">{title}</h2>
      {empty ? (
        <p className="py-10 text-center text-muted">Not enough data yet.</p>
      ) : (
        <>
          <div aria-hidden="true" className="mt-3 h-60 w-full">
            {children}
          </div>
          {legend}
          <figcaption className="mt-2 text-sm text-muted">{caption}</figcaption>
        </>
      )}
    </figure>
  );
}
