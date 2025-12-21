import { useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { QRCodeCanvas } from "qrcode.react";
import { api } from "../../api/client";
import { FormError, Icon } from "../../ui";
import { Card, apiMessage, btnPrimary, btnSecondary } from "./shared";

export default function QueueSection({ slug, initialOpen }: { slug: string; initialOpen?: boolean }) {
  const [toggled, setToggled] = useState<boolean>();
  const isOpen = toggled ?? initialOpen;
  const qc = useQueryClient();
  const [cancelled, setCancelled] = useState<number>();
  const box = useRef<HTMLDivElement>(null);
  const link = `${window.location.origin}/b/${slug}`;
  const toggle = useMutation({
    mutationFn: (action: "open" | "close") => api<{ is_open: boolean }>(`/api/business/queue/${action}`, { method: "POST" }),
    onSuccess: (r) => {
      setToggled(r.is_open);
      setCancelled(undefined);
    },
  });
  const closeCancel = useMutation({
    mutationFn: () => api<{ is_open: boolean; cancelled: number }>("/api/business/queue/close-and-cancel", { method: "POST" }),
    onSuccess: (r) => {
      setToggled(r.is_open);
      setCancelled(r.cancelled);
      return qc.invalidateQueries({ queryKey: ["business"] });
    },
  });

  function onCloseAndCancel() {
    if (!window.confirm("Close the queue and cancel everyone still waiting? They'll be notified.")) return;
    closeCancel.mutate();
  }

  function download() {
    const canvas = box.current?.querySelector("canvas");
    if (!canvas) return;
    const a = document.createElement("a");
    a.href = canvas.toDataURL("image/png");
    a.download = `queueless-${slug}.png`;
    a.click();
  }

  return (
    <Card title="Queue and join link" description="Open the queue each day, then print the QR code or share the link so customers can join.">
      <FormError>{toggle.isError ? apiMessage(toggle.error) : closeCancel.isError ? apiMessage(closeCancel.error) : undefined}</FormError>
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" className={btnPrimary} disabled={toggle.isPending || closeCancel.isPending} onClick={() => toggle.mutate("open")}>
          <Icon name="play" className="h-4 w-4" />
          Open queue
        </button>
        <button type="button" className={btnSecondary} disabled={toggle.isPending || closeCancel.isPending} onClick={() => toggle.mutate("close")}>
          <Icon name="pause" className="h-4 w-4" />
          Close queue
        </button>
        <button type="button" className={btnSecondary} disabled={toggle.isPending || closeCancel.isPending} onClick={onCloseAndCancel}>
          <Icon name="x" className="h-4 w-4" />
          Close and cancel remaining
        </button>
        {isOpen !== undefined && (
          <span
            role="status"
            className={`inline-flex items-center gap-2 rounded-full px-3 py-1.5 text-sm font-semibold ${
              isOpen ? "bg-emerald-50 text-emerald-800" : "bg-slate-100 text-slate-700"
            }`}
          >
            <span aria-hidden="true" className={`h-2 w-2 rounded-full ${isOpen ? "bg-emerald-500" : "bg-slate-400"}`} />
            Queue is {isOpen ? "open" : "closed"}
          </span>
        )}
      </div>
      {cancelled !== undefined && <p className="mt-3 text-sm font-semibold text-ink">Cancelled {cancelled} tickets</p>}
      <div className="mt-6 grid gap-5 sm:grid-cols-[auto_minmax(0,1fr)] sm:items-center">
        <div ref={box} className="w-fit rounded-2xl border border-line bg-surface p-3 shadow-sm">
          <QRCodeCanvas value={link} size={176} marginSize={1} />
        </div>
        <div className="min-w-0">
          <p className="text-sm font-semibold text-ink">Public join link</p>
          <p className="mt-1.5 flex items-start gap-2 rounded-xl bg-slate-50 px-3 py-2.5 text-sm font-medium text-primary-ink">
            <Icon name="link" className="mt-0.5 h-4 w-4" />
            <span className="break-all">{link}</span>
          </p>
          <button type="button" className={`${btnSecondary} mt-3`} onClick={download}>
            <Icon name="download" className="h-4 w-4" />
            Download QR code (PNG)
          </button>
        </div>
      </div>
    </Card>
  );
}
