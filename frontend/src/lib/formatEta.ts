import type { EtaOut } from "../api/types";

export function formatEta(eta: EtaOut | null): string {
  if (eta === null) return "Waiting for a counter to open";
  if (eta.p90_min < 5) return "< 5 min";
  return `${eta.p10_min}–${eta.p90_min} min`;
}
