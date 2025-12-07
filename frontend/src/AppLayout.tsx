import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { ME_KEY, post, useMe } from "./api/client";
import { Icon, Logo, buttonCls, type IconName } from "./ui";
import DemoBanner from "./components/DemoBanner";
import ThemeToggle from "./theme/ThemeToggle";
import { DemoNowProvider } from "./demo/clock";
import { useDemoState } from "./demo/useDemoState";

const link = ({ isActive }: { isActive: boolean }) =>
  `group inline-flex min-h-11 shrink-0 items-center gap-3 rounded-2xl px-3.5 text-sm font-semibold transition-colors duration-150 lg:w-full ${
    isActive ? "bg-primary-soft text-primary-ink" : "text-muted hover:bg-canvas hover:text-ink"
  }`;

function Tab({ to, icon, children }: { to: string; icon: IconName; children: string }) {
  return (
    <NavLink to={to} className={link}>
      <Icon name={icon} className="h-[18px] w-[18px]" />
      <span className="sr-only sm:not-sr-only">{children}</span>
    </NavLink>
  );
}

function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]!.toUpperCase())
    .join("");
}

/** Top nav for signed-in pages: Console, Settings (owners only), Log out. */
export default function AppLayout() {
  const me = useMe();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const demo = useDemoState().data;

  async function logout() {
    try {
      await post("/api/auth/logout", {});
    } catch {
      // the session is dropped client-side either way
    }
    // drop the cached user (not set it to null) so the next sign-in re-checks instead of bouncing to /login
    qc.removeQueries({ queryKey: ME_KEY });
    navigate("/login");
  }

  const biz = me.data?.business.name;

  return (
    <div className="min-h-screen">
      {/* Sidebar on large screens, a top bar below that. One nav, so links are never duplicated. */}
      <aside className="sticky top-0 z-30 border-b border-line bg-surface/90 backdrop-blur lg:fixed lg:inset-y-3 lg:left-3 lg:w-64 lg:rounded-[28px] lg:border lg:border-surface lg:bg-surface lg:shadow-card">
        <div className="flex h-16 items-center gap-1 px-3 sm:gap-2 sm:px-4 lg:h-full lg:flex-col lg:items-stretch lg:gap-0 lg:p-5">
          <span className="mr-1 sm:mr-2 lg:mb-8 lg:mr-0 lg:px-1.5 lg:pt-1">
            <Logo compact />
          </span>
          <nav aria-label="Main" className="flex min-w-0 flex-1 gap-1 overflow-x-auto lg:flex-none lg:flex-col lg:overflow-visible">
            <p className="mb-2 hidden px-3.5 text-xs font-semibold uppercase tracking-wider text-muted lg:block">Workspace</p>
            <Tab to="/app/console" icon="grid">
              Console
            </Tab>
            {me.data?.role === "owner" && (
              <>
                <Tab to="/app/dashboard" icon="chart">
                  Dashboard
                </Tab>
                <Tab to="/app/settings" icon="sliders">
                  Settings
                </Tab>
              </>
            )}
          </nav>
          <div className="lg:mt-auto lg:space-y-3">
            {me.data && (
              <div className="hidden items-center gap-3 rounded-2xl bg-canvas p-3 lg:flex">
                <span aria-hidden="true" className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-primary text-sm font-bold text-on-primary">
                  {initials(me.data.business.name)}
                </span>
                <span className="min-w-0 leading-tight">
                  <span className="block truncate text-sm font-semibold text-ink">{me.data.business.name}</span>
                  <span className="block truncate text-xs text-muted">{me.data.user.email}</span>
                </span>
              </div>
            )}
            <div className="flex items-center lg:gap-1">
              <ThemeToggle className="lg:rounded-2xl" />
              <button type="button" onClick={logout} className={buttonCls("ghost", "md", "px-3.5 text-sm lg:flex-1 lg:justify-start lg:rounded-2xl")}>
              <Icon name="logout" className="h-[18px] w-[18px]" />
              <span className="sr-only sm:not-sr-only">Log out</span>
            </button>
            </div>
          </div>
        </div>
      </aside>

      <div className="lg:pl-[17.5rem]">
        {demo && (
          <div className="lg:px-3 lg:pt-3">
            <div className="overflow-hidden lg:rounded-2xl">
              <DemoBanner clock={demo} expiresAt={demo.expires_at} />
            </div>
          </div>
        )}
        {biz && (
          <header className="mx-auto hidden w-full max-w-6xl items-center justify-between px-6 pt-6 lg:flex">
            <p className="text-sm text-muted">
              <span className="font-semibold text-ink">{biz}</span>
            </p>
            <span aria-hidden="true" className="grid h-10 w-10 place-items-center rounded-full border border-surface bg-surface text-sm font-bold text-primary-ink shadow-card">
              {initials(biz)}
            </span>
          </header>
        )}
        <DemoNowProvider clock={demo}>
          <Outlet />
        </DemoNowProvider>
      </div>
    </div>
  );
}
