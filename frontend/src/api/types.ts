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
