import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { subscribeToPush } from "../../lib/push";
import { FormError, Icon, buttonCls } from "../../ui";

export function EnablePush({ token }: { token: string }) {
  const [done, setDone] = useState(false);
  const supported = typeof window !== "undefined" && "PushManager" in window;
  const key = useQuery({
    queryKey: ["push-key"],
    queryFn: () => api<{ public_key: string | null }>("/api/public/push/key"),
    enabled: supported,
    staleTime: Infinity,
    retry: false,
  });
  const enable = useMutation({
    mutationFn: async (publicKey: string) => {
      const perm = await Notification.requestPermission();
      if (perm !== "granted") throw new Error("denied");
      await subscribeToPush(publicKey, token);
    },
    onSuccess: () => setDone(true),
  });

  const denied = typeof Notification !== "undefined" && Notification.permission === "denied";
  const publicKey = key.data?.public_key;
  if (!supported || !publicKey || (denied && !done)) return null;

  if (done) {
    return (
      <p className="mt-5 flex items-center justify-center gap-2 text-sm font-semibold text-emerald-700">
        <Icon name="check" className="h-5 w-5" />
        Notifications are on
      </p>
    );
  }
  return (
    <div className="mt-5">
      <FormError>{enable.isError ? "Couldn't turn on notifications. Please try again." : null}</FormError>
      <button type="button" onClick={() => enable.mutate(publicKey)} disabled={enable.isPending} className={buttonCls("secondary", "lg", "w-full")}>
        <Icon name="bell" />
        Turn on notifications
      </button>
    </div>
  );
}
