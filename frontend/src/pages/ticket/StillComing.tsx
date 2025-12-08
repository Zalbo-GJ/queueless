import { useMutation } from "@tanstack/react-query";
import { post } from "../../api/client";
import type { TicketView } from "../../api/types";
import { FormError, Icon, buttonCls } from "../../ui";

export function StillComing({ token, onUpdate }: { token: string; onUpdate: (t: TicketView) => void }) {
  const confirm = useMutation({
    mutationFn: () => post<TicketView>(`/api/public/tickets/${encodeURIComponent(token)}/still-coming`, {}),
    onSuccess: onUpdate,
  });
  return (
    <div role="alert" className="mt-5 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-4 text-left">
      <p className="flex items-center gap-2 text-base font-bold text-amber-900">
        <Icon name="alert" className="h-5 w-5 text-amber-600" />
        Are you still coming?
      </p>
      <p className="mt-1 text-sm text-amber-900/80">Confirm so we keep your place in line.</p>
      <div className="mt-3">
        <FormError>{confirm.isError ? "Couldn't confirm. Please try again." : null}</FormError>
        <button type="button" onClick={() => confirm.mutate()} disabled={confirm.isPending} className={buttonCls("success", "lg", "w-full")}>
          Yes, I'm coming
        </button>
      </div>
    </div>
  );
}
