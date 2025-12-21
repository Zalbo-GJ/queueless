import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, post } from "../api/client";
import type { DemoState } from "../api/types";

export const DEMO_KEY = ["demo-state"] as const;

/** The sandbox's demo state, or null for a normal business (the API answers 404). */
export function useDemoState() {
  return useQuery({
    queryKey: DEMO_KEY,
    queryFn: async (): Promise<DemoState | null> => {
      try {
        return await api<DemoState>("/api/demo/state");
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
    retry: false,
    // re-anchor the demo clock now and then; a normal business never asks again
    refetchInterval: (q) => (q.state.data ? 10_000 : false),
  });
}

/** POSTs a demo action and stores the returned state. */
export function useDemoAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) => post<DemoState>(path, body ?? {}),
    onSuccess: (state) => qc.setQueryData(DEMO_KEY, state),
  });
}
