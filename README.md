<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/hero-dark.svg">
  <img src="docs/hero-light.svg" alt="QueueLess: Live queues for walk-in services: customers join from their phone and get told when to leave home, not just where they are in line." width="100%">
</picture>

<p align="center">
  <a href="https://queueless-gryi.onrender.com"><img src="https://img.shields.io/badge/▶_Open_live_demo-5b5bd6?style=for-the-badge" alt="Open live demo"></a>
  <a href="#-quick-start"><img src="https://img.shields.io/badge/Quick_start-30363d?style=for-the-badge" alt="Quick start"></a>
  <br>
  <img src="https://img.shields.io/badge/React-20232A?style=flat-square&logo=react&logoColor=61DAFB" alt="React"> <img src="https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white" alt="TypeScript"> <img src="https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python"> <img src="https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL">
</p>

<table>
  <tr>
    <td width="50%" valign="top">📱&nbsp; <b>Join from a phone:</b> no app or account; pick a service and get a ticket with a predicted wait range</td>
    <td width="50%" valign="top">🏠&nbsp; <b>Leave-home time:</b> predicted call time minus travel time, with push or SMS when it's time to set off</td>
  </tr>
  <tr>
    <td width="50%" valign="top">🧑‍💼&nbsp; <b>Staff console:</b> call, serve, skip and transfer tickets; counters can serve different mixes of services</td>
    <td width="50%" valign="top">📊&nbsp; <b>Dashboard:</b> throughput, wait times and how accurate the predictions were (% within range)</td>
  </tr>
  <tr>
    <td width="50%" valign="top">⚡&nbsp; <b>Live everywhere:</b> every queue change goes out over WebSockets through Redis pub-sub</td>
    <td width="50%" valign="top">🎮&nbsp; <b>One-click demo:</b> a private sandbox service center with two weeks of history and a simulated busy day at 10× speed</td>
  </tr>
</table>

<h3 align="center">📸 Screens</h3>

<table>
  <tr>
    <td width="50%" align="center" valign="top"><a href="docs/screens/01-landing.jpg"><img src="docs/screens/01-landing.jpg" alt="Landing: The pitch: know when to leave home, with a one-click demo"></a><br><b>Landing</b><br><sub>The pitch: know when to leave home, with a one-click demo</sub></td>
    <td width="50%" align="center" valign="top"><a href="docs/screens/02-staff-console.jpg"><img src="docs/screens/02-staff-console.jpg" alt="Staff console: Serve the current ticket while the live queue shows each wait range"></a><br><b>Staff console</b><br><sub>Serve the current ticket while the live queue shows each wait range</sub></td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top"><a href="docs/screens/03-dashboard.jpg"><img src="docs/screens/03-dashboard.jpg" alt="Dashboard: Throughput, waits and how often predictions landed in range"></a><br><b>Dashboard</b><br><sub>Throughput, waits and how often predictions landed in range</sub></td>
    <td width="50%" align="center" valign="top"><a href="docs/screens/04-customer-view.jpg"><img src="docs/screens/04-customer-view.jpg" alt="Customer view: Join from a phone, then watch your ticket update live"></a><br><b>Customer view</b><br><sub>Join from a phone, then watch your ticket update live</sub></td>
  </tr>
</table>

<a id="-quick-start"></a>

<details>
<summary><b>🚀 Quick start</b></summary>

```bash
docker compose up --build
```

Opens the app at http://localhost:5173 and API docs at http://localhost:8000/docs. Compose starts Postgres, Redis, the API (runs migrations), the arq worker and Vite.

</details>

<details>
<summary><b>🧰 Tech stack</b></summary>

| Layer | Tools |
| --- | --- |
| Frontend | React 18, TypeScript, Tailwind, TanStack Query, Recharts, Vite |
| API | FastAPI, SQLAlchemy (asyncpg), Alembic, WebSockets |
| Jobs | arq worker on Redis: timers, push/SMS, demo simulator |
| Data | Postgres, Redis |
| Tests | pytest + testcontainers, Vitest + msw, Playwright E2E, GitHub Actions |
| Deploy | Docker, Fly.io (app + worker processes) |

</details>

<details>
<summary><b>🏗️ Architecture</b></summary>

```mermaid
flowchart LR
  subgraph Browser
    C[Customer PWA<br/>join · ticket · offline page]
    S[Staff console<br/>& dashboard]
  end
  subgraph App["API process (FastAPI)"]
    R[REST /api]
    W[WebSocket /ws<br/>live snapshots]
    SPA[Static SPA<br/>QL_STATIC_DIR]
  end
  subgraph Worker["Worker process (arq)"]
    T[Timers: grace / no-show,<br/>leave-now alerts]
    N[Push & SMS delivery]
    SIM[Demo simulator<br/>sim_tick]
    CR[Cron: sandbox expiry]
  end
  PG[(Postgres)]
  RD[(Redis)]

  C & S --> R & W & SPA
  R --> PG
  R -- enqueue jobs / pub-sub / rate limits --> RD
  W -- subscribe --> RD
  RD --> Worker
  Worker --> PG
  Worker -- publish changes --> RD
```

- **One image, two processes.** The same Docker image runs `uvicorn` (`app`) and `arq` (`worker`).
- **Live updates.** Every queue change publishes to Redis. Each WebSocket connection re-sends a fresh snapshot to its clients.
- **Frontend.** React 18, TypeScript, Tailwind and TanStack Query, built by Vite. In production the API serves the built files and falls back to `index.html` for client routes.

</details>

<details>
<summary><b>📈 How prediction works</b></summary>

Code: `backend/app/prediction/`.

1. **Service times are learned per service.** Each completed service updates an exponentially weighted mean and variance (α = 0.2), so the estimate follows recent days. Until a service has 5 samples, it uses the owner's default duration with a wide spread.
2. **The queue is simulated forward.** Every open counter becomes a slot with a "free at" time:
   - a busy counter is free at its start time plus the mean service time, but never sooner than a minute from now;
   - an idle counter is free now.
3. **Tickets are assigned in queue order.** Each waiting ticket takes the earliest-free counter that serves its service, so counter service mixes are respected. That slot then moves forward by one mean service time, and its variance grows by one service variance.
4. **The range is shown, not just a number.** Each ticket gets a median (p50) and an 80% band: p10 and p90 = p50 ∓ 1.28·σ. The ticket page shows the band, and **leave at** = predicted call time − travel time − buffer.
5. **Predictions are graded.** The value predicted at join time is stored on the ticket. The dashboard compares it with the actual wait (mean error, % within range), so the predictor's quality is visible.

</details>

<details>
<summary><b>🔒 How concurrency is handled</b></summary>

Two staff clicking **Call next** at the same moment, or a timer firing while a clerk acts, must never double-serve a ticket.

- **Counter row locks.** Every counter action locks its counter (`SELECT … FOR UPDATE`) and heals a stale "current ticket" pointer under that lock.
- **Call next skips locked rows.** It picks the next ticket with `FOR UPDATE SKIP LOCKED`, so two counters calling at once get two different tickets instead of one blocking the other.
- **Atomic ticket numbers.** Ticket numbers (`D012`) come from a single `INSERT … ON CONFLICT DO UPDATE … RETURNING` per queue and service.
- **Timers re-check state under lock.** Timer jobs (grace expiry, no-show) lock the ticket and re-check its state before acting, so a late job is a no-op.
- **Notifications are idempotent.** Partial unique indexes on `(ticket, dedupe_key, channel)` mean a retried job never sends the same alert twice.
- **Business settings are locked.** Settings writes lock the business row, so a settings save can't clobber the running simulation's state.

</details>

<details>
<summary><b>🎬 The demo simulation</b></summary>

**Open live demo** builds a private sandbox, "Demo City Service Center", from scratch.

**Setup:**
- 3 services and 3 counters with overlapping service mixes.
- Two weeks of seeded history.
- A queue of 12 waiting and 3 being served at 10:00 on the latest weekday.

**Demo time:**
- Demo time runs **10× faster**: a `ScaledClock` anchored per sandbox.
- Every component (predictions, timers, dashboard "today") reads time through that business's clock.

**Simulation:**
- **Run a busy day** starts an arq job chain, `sim_tick`, every 3 s real time (30 s demo time).
- Each tick:
  - brings Poisson walk-ins at about 0.3 per minute (the first tick always brings one);
  - serves tickets at the sim-driven counters;
  - applies seeded no-shows and cancellations to simulated customers only.
- Each run has a generation number, so a paused or restarted run's stale jobs exit on their own.

**Takeover:**
- **Take over Counter N** hands one counter to the visitor and leaves the rest simulated.
- The console rejects actions on simulated counters with `409 simulated_counter`.

**Limits:**
- Sandboxes expire after 60 minutes; a cron job deletes them.
- Each IP gets 1 sandbox. A repeat click signs the visitor back into it, matched by an HMAC of the IP, not the raw IP.
- At most `QL_MAX_SANDBOXES` (50) exist; the oldest is evicted.

</details>

<details>
<summary><b>🚦 Abuse limits</b></summary>

Per-IP fixed windows in Redis. Over the limit, the API returns `429 {"detail":"rate_limited"}` with `Retry-After`. If Redis is down, the limiter **fails open**: rate limiting never takes the site down.

| Endpoint | Limit |
|---|---|
| `POST /api/auth/signup` | 5 / hour |
| `POST /api/auth/login` | 10 / minute |
| `POST /api/public/businesses/{slug}/tickets` (join) | 10 / minute |
| `POST /api/auth/demo` | 10 / hour |

Behind a proxy, set `QL_CLIENT_IP_HEADER` to the header that proxy sets and strips, for example `Fly-Client-IP`.

</details>

<details>
<summary><b>🧪 Tests</b></summary>

**Backend** (Postgres and Redis come up in testcontainers):

```bash
cd backend && uv run pytest -q
```

```bash
cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app
```

**Frontend** (Vitest with msw):

```bash
cd frontend && npm test && npm run lint && npm run typecheck
```

**End-to-end** (Playwright, against the running compose stack):

```bash
cd frontend && npm run e2e
```

CI (`.github/workflows/ci.yml`) runs all of these, plus a production image build.

</details>

<details>
<summary><b>🚀 Deploy (Fly.io)</b></summary>

The root `Dockerfile` builds the frontend, then a slim Python image that serves it (`QL_STATIC_DIR=/app/static`). `fly.toml` runs two processes from that image, `app` and `worker`, and runs `alembic upgrade head` as the release command.

```bash
fly launch --no-deploy --copy-config
```

```bash
fly postgres create && fly postgres attach <pg-app>
```

```bash
fly redis create
```

```bash
fly secrets set QL_DATABASE_URL=postgresql+asyncpg://... QL_REDIS_URL=redis://... QL_JWT_SECRET=$(openssl rand -hex 32)
```

```bash
fly deploy
```

Optional secrets:
- Web push: `QL_VAPID_PUBLIC_KEY`, `QL_VAPID_PRIVATE_KEY`, `QL_VAPID_SUBJECT`
- SMS: `QL_TWILIO_ACCOUNT_SID`, `QL_TWILIO_AUTH_TOKEN`, `QL_TWILIO_FROM`

`fly postgres attach` sets a `postgres://` `DATABASE_URL`. Set `QL_DATABASE_URL` with the `postgresql+asyncpg://` scheme.

</details>

<p align="right"><sub>Made by <a href="https://github.com/Zalbo-GJ">Zalbo</a> · more projects on my profile</sub></p>
