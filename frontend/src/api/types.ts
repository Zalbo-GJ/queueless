export type TicketStatus =
  | "waiting"
  | "called"
  | "serving"
  | "done"
  | "cancelled"
  | "no_show"
  | "expired";

export type CounterStatus = "open" | "paused" | "closed";

export interface EtaOut {
  position: number;
  p10_min: number;
  p50_min: number;
  p90_min: number;
}

/** A sandbox's simulated clock: `sim_now` advances `scale`× real time. */
export interface DemoClock {
  sim_now: string;
  scale: number;
}

export interface DemoState extends DemoClock {
  running: boolean;
  taken_over: string[];
  /** Real time (ISO) when the sandbox is deleted. */
  expires_at: string;
  counters: { id: string; name: string }[];
}

export interface TicketView {
  display_code: string;
  service_name: string;
  status: TicketStatus;
  position: number | null;
  eta: EtaOut | null;
  counter_name: string | null;
  queue_open: boolean;
  notifications: TicketNotification[];
  travel_time_min: number | null;
  /** ISO datetime; only while waiting with an ETA and travel time set. */
  leave_at: string | null;
  still_coming_pending: boolean;
  demo?: DemoClock | null;
}

export interface TicketNotification {
  kind: string;
  text: string;
  at: string;
}

export interface NowServing {
  counter_name: string;
  display_code: string;
}

export interface PublicSnapshot {
  queue_id: string;
  is_open: boolean;
  now_serving: NowServing[];
  waiting_count_by_service: Record<string, number>;
  generated_at: string;
  demo?: DemoClock | null;
}

export interface TicketRow {
  id: string;
  display_code: string;
  service_id: string;
  customer_name: string;
  status: TicketStatus;
  position: number | null;
  eta: EtaOut | null;
  joined_at: string;
  skip_count: number;
  /** When the ticket was called (ISO); null if never called. */
  called_at: string | null;
}

export interface CounterRow {
  id: string;
  name: string;
  status: CounterStatus;
  service_ids: string[];
  current: TicketRow | null;
}

export interface StaffSnapshot {
  queue_id: string;
  is_open: boolean;
  counters: CounterRow[];
  waiting: TicketRow[];
  generated_at: string;
  /** Seconds a called customer has before being auto-marked no-show. */
  grace_period_s: number;
}

export interface ServiceInfo {
  id: string;
  name: string;
  waiting: number;
  /** ETA range a ticket joining this service now would get; null when no counter can serve it. */
  typical_wait: EtaOut | null;
}

export interface BusinessPublic {
  name: string;
  is_open: boolean;
  services: ServiceInfo[];
  demo?: DemoClock | null;
}

export interface JoinIn {
  service_id: string;
  customer_name: string;
  phone?: string | null;
}

export interface JoinOut {
  token: string;
  display_code: string;
  demo?: DemoClock | null;
}

export interface UserOut {
  id: string;
  email: string;
}

export interface BusinessOut {
  id: string;
  slug: string;
  name: string;
  timezone: string;
}

export interface Me {
  user: UserOut;
  business: BusinessOut;
  role: "owner" | "staff";
  must_change_password: boolean;
}

export interface SignupIn {
  email: string;
  password: string;
  business_name: string;
  timezone: string;
}

export interface DashboardKpis {
  tickets: number;
  served: number;
  avg_wait_s: number | null;
  p90_wait_s: number | null;
  /** 0–1 */
  no_show_rate: number | null;
  /** 0–1 */
  cancel_rate: number | null;
  mae_s: number | null;
  /** 0–100 */
  within_range_pct: number | null;
}

export interface DashboardServiceRow {
  service_id: string;
  name: string;
  tickets: number;
  served: number;
  avg_wait_s: number | null;
  avg_service_s: number | null;
}

export interface DashboardStaffRow {
  user_id: string;
  email: string;
  served: number;
  avg_service_s: number | null;
}

export interface Dashboard {
  from: string;
  to: string;
  timezone: string;
  kpis: DashboardKpis;
  services: DashboardServiceRow[];
  staff: DashboardStaffRow[];
  queue_length: { time: string; waiting: number }[];
  /** 24 buckets, business-local hour 0–23 */
  served_per_hour: number[];
  accuracy: {
    points: { predicted_s: number; actual_s: number; within: boolean }[];
    mae_s: number | null;
    within_range_pct: number | null;
  };
}
