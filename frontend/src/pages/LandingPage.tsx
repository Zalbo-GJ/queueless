import { Link } from "react-router-dom";
import { useStartDemo } from "../TryDemo";
import ThemeToggle from "../theme/ThemeToggle";
import { FormError, Icon, Logo, Spinner, buttonCls, type IconName } from "../ui";

const FEATURES: { icon: IconName; title: string; text: string }[] = [
  { icon: "users", title: "Live place in line", text: "Every change reaches every phone within a second." },
  { icon: "clock", title: "A wait range, not a guess", text: "Predictions learn from real service times and show how sure they are." },
  { icon: "bell", title: "Leave home on time", text: "Customers set their travel time and get told when to set off." },
];

const STEPS: { title: string; text: string }[] = [
  { title: "Scan and join", text: "A QR code at the door or a link on your site. No app, no account." },
  { title: "Wait anywhere", text: "A live position and a predicted range that tightens as the line moves." },
  { title: "Arrive just in time", text: "A nudge when it's time to leave, and another when the counter calls." },
];

/** Decorative product preview: a customer's ticket with a staff console card behind it. */
function Preview() {
  return (
    <div aria-hidden="true" className="relative mx-auto w-full max-w-md select-none lg:mx-0 lg:ml-auto">
      <div className="absolute -inset-10 -z-10 rounded-full bg-primary/20 blur-3xl" />

      {/* console card, tucked behind */}
      <div className="absolute -left-6 top-10 hidden w-56 -rotate-6 rounded-3xl border border-surface/80 bg-surface/80 p-4 shadow-lift backdrop-blur sm:block lg:-left-24">
        <p className="text-[11px] font-semibold uppercase tracking-[0.14em] text-slate-400">Counter 2</p>
        <p className="mt-2 text-xs font-semibold text-muted">Now serving</p>
        <p className="text-4xl font-extrabold leading-none tracking-[-0.04em] text-ink">P-007</p>
        <div className="mt-4 flex gap-1.5">
          <span className="h-8 flex-1 rounded-full bg-ink" />
          <span className="h-8 w-8 rounded-full bg-canvas" />
        </div>
      </div>

      {/* ticket */}
      <div className="relative ml-auto w-[19rem] rounded-[32px] border border-surface bg-surface p-6 shadow-lift sm:w-80">
        <div className="flex items-center justify-between">
          <span className="rounded-full bg-primary-soft px-2.5 py-1 text-xs font-semibold text-primary-ink">Passports</span>
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-emerald-700">
            <span className="h-1.5 w-1.5 rounded-full bg-emerald-500 ring-4 ring-emerald-500/15" />
            Live
          </span>
        </div>
        <p className="mt-5 text-xs font-semibold text-muted">Your ticket</p>
        <p className="mt-1 text-6xl font-extrabold leading-none tracking-[-0.05em] text-ink">D-014</p>

        <div className="mt-6 grid grid-cols-2 gap-3">
          <div className="rounded-2xl bg-canvas p-3">
            <p className="text-[11px] font-semibold text-muted">Ahead of you</p>
            <p className="mt-0.5 text-xl font-bold text-ink">3</p>
          </div>
          <div className="rounded-2xl bg-canvas p-3">
            <p className="text-[11px] font-semibold text-muted">Predicted wait</p>
            <p className="mt-0.5 text-xl font-bold text-ink">12–18 min</p>
          </div>
        </div>

        <div className="mt-4">
          <div className="relative h-2 rounded-full bg-canvas">
            <div className="absolute inset-y-0 left-[38%] right-[30%] rounded-full bg-primary/30" />
            <div className="absolute -top-1 left-[52%] h-4 w-1 rounded-full bg-primary" />
          </div>
        </div>

        <div className="mt-5 flex items-center gap-3 rounded-2xl bg-ink p-3.5 text-on-primary">
          <span className="grid h-9 w-9 place-items-center rounded-xl bg-surface/10">
            <Icon name="bell" className="h-4 w-4" />
          </span>
          <span className="leading-tight">
            <span className="block text-[11px] font-semibold text-on-primary/60">15 min away</span>
            <span className="block text-sm font-semibold">Leave home at 10:42</span>
          </span>
        </div>
      </div>

      {/* floating notification */}
      <div className="absolute -bottom-6 -left-2 flex items-center gap-2.5 rounded-2xl border border-surface bg-surface/90 px-3.5 py-2.5 shadow-lift backdrop-blur sm:-left-10">
        <span className="grid h-7 w-7 place-items-center rounded-full bg-emerald-50 text-emerald-600">
          <Icon name="check" className="h-4 w-4" />
        </span>
        <span className="text-xs font-semibold text-ink">D-013 called to counter 1</span>
      </div>
    </div>
  );
}

/** Public front door: the pitch and one button into a live sandbox. */
export default function LandingPage() {
  const demo = useStartDemo();

  return (
    <div className="relative min-h-screen overflow-hidden bg-canvas">
      {/* lavender wash + fine grid, faded toward the bottom */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-[52rem] bg-[radial-gradient(70%_60%_at_80%_10%,rgb(var(--color-primary)/0.22),transparent_70%),radial-gradient(50%_50%_at_0%_0%,rgb(var(--color-primary-soft)),transparent_70%)]"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-[44rem] bg-[linear-gradient(rgb(var(--color-ink)/0.04)_1px,transparent_1px),linear-gradient(90deg,rgb(var(--color-ink)/0.04)_1px,transparent_1px)] bg-[size:56px_56px] [mask-image:radial-gradient(70%_60%_at_50%_0%,black,transparent)]"
      />

      <header className="relative mx-auto w-full max-w-6xl px-4 pt-4 sm:px-6">
        <div className="flex h-14 items-center gap-3 rounded-full border border-surface/80 bg-surface/70 pl-4 pr-2 shadow-card backdrop-blur">
          <Logo />
          <ThemeToggle className="ml-auto min-h-10" />
          <nav aria-label="Account" className="flex items-center gap-1">
            <Link to="/login" className={buttonCls("ghost", "md", "min-h-10 px-4 text-sm")}>
              Log in
            </Link>
            <Link to="/signup" className={buttonCls("primary", "md", "min-h-10 px-4 text-sm")}>
              Sign up
            </Link>
          </nav>
        </div>
      </header>

      <main className="relative">
        <section className="mx-auto grid w-full max-w-6xl items-center gap-16 px-4 pb-24 pt-16 sm:px-6 sm:pt-24 lg:grid-cols-[1.1fr_1fr] lg:gap-10">
          <div className="animate-fade-up">
            <p className="inline-flex items-center gap-2 rounded-full border border-surface bg-surface/70 px-3 py-1.5 text-xs font-semibold text-primary-ink shadow-card backdrop-blur">
              <span className="h-1.5 w-1.5 rounded-full bg-primary" />
              Live queues for walk-in services
            </p>
            <h1 className="mt-6 text-balance text-[2.75rem] font-extrabold leading-[1.02] tracking-[-0.035em] text-ink sm:text-6xl lg:text-[4.25rem]">
              Know when to leave home,{" "}
              <span className="font-display text-[1.12em] font-normal italic tracking-[-0.01em] text-primary">
                not just where you are in line.
              </span>
            </h1>
            <p className="mt-6 max-w-xl text-pretty text-lg leading-relaxed text-muted sm:text-xl">
              QueueLess runs a live queue for walk-in services: customers join from their phone, watch a predicted wait
              range, and get told when to set off.
            </p>
            <div className="mt-10 flex flex-wrap items-center gap-3">
              {demo.enabled && (
                <button type="button" onClick={demo.start} disabled={demo.busy} className={buttonCls("primary", "xl", "shadow-lift")}>
                  {demo.busy ? <Spinner /> : <Icon name="play" className="h-5 w-5" />}
                  Open live demo
                </button>
              )}
              <Link to="/signup" className={buttonCls("secondary", "xl", "border-surface bg-surface/80 backdrop-blur")}>
                Set up your business
                <Icon name="arrowRight" className="h-5 w-5" />
              </Link>
            </div>
            {demo.enabled && (
              <p className="mt-4 text-sm text-muted">
                No sign-up. Your own sandbox of a busy service center, running 10× faster, for one hour.
              </p>
            )}
            <div className="mt-3 max-w-md">
              <FormError>{demo.failed ? "Couldn't start the demo. Please try again." : undefined}</FormError>
            </div>
          </div>
          <Preview />
        </section>

        <section aria-labelledby="how" className="border-y border-line/80 bg-surface">
          <div className="mx-auto w-full max-w-6xl px-4 py-20 sm:px-6">
            <h2 id="how" className="max-w-xl text-3xl font-extrabold tracking-[-0.03em] text-ink sm:text-4xl">
              The waiting room, <span className="font-display font-normal italic text-primary">moved to their pocket.</span>
            </h2>
            <ol className="mt-12 grid gap-10 sm:grid-cols-3">
              {STEPS.map((s, i) => (
                <li key={s.title} className="border-t border-line pt-6">
                  <span className="font-display text-5xl leading-none text-primary">0{i + 1}</span>
                  <h3 className="mt-4 text-lg font-bold text-ink">{s.title}</h3>
                  <p className="mt-1.5 leading-relaxed text-muted">{s.text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section aria-label="Features" className="mx-auto w-full max-w-6xl px-4 py-20 sm:px-6">
          <ul className="grid gap-4 sm:grid-cols-3">
            {FEATURES.map((f) => (
              <li key={f.title} className="group rounded-[28px] border border-surface bg-surface p-7 shadow-card transition-shadow duration-200 hover:shadow-lift">
                <span className="grid h-11 w-11 place-items-center rounded-2xl bg-primary-soft text-primary transition-colors duration-200 group-hover:bg-primary group-hover:text-on-primary">
                  <Icon name={f.icon} className="h-5 w-5" />
                </span>
                <h2 className="mt-6 text-lg font-bold text-ink">{f.title}</h2>
                <p className="mt-1.5 leading-relaxed text-muted">{f.text}</p>
              </li>
            ))}
          </ul>
        </section>
      </main>

      <footer className="relative border-t border-line/80">
        <div className="mx-auto flex w-full max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-8 text-sm text-muted sm:px-6">
          <Logo />
          <p>© {new Date().getFullYear()} QueueLess. Less waiting, more living.</p>
        </div>
      </footer>
    </div>
  );
}
