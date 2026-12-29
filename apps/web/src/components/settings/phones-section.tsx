"use client";

import { useEffect, useState } from "react";
import { Smartphone } from "lucide-react";
import { Alert, Badge, Button, ConfirmDialog, Skeleton } from "@/components/ui";
import { ApiError } from "@/lib/api";
import { devices, formatCountdown, secondsLeft, type Device, type Pairing } from "@/lib/devices";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useAsync } from "@/lib/use-async";

function PairingCode({ pairing, onDone }: { pairing: Pairing; onDone: () => void }) {
  const [left, setLeft] = useState(() => secondsLeft(pairing.expires_at));
  useEffect(() => {
    const id = window.setInterval(() => setLeft(secondsLeft(pairing.expires_at)), 1000);
    return () => window.clearInterval(id);
  }, [pairing.expires_at]);

  if (left === 0) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-md)] border border-border px-4 py-3">
        <p className="text-sm text-ink-2">That code expired. Make a new one when the phone is ready.</p>
        <Button variant="ghost" onClick={onDone}>
          Close
        </Button>
      </div>
    );
  }
  return (
    <div className="flex flex-col gap-3 rounded-[var(--radius-md)] border border-accent/40 bg-accent/5 px-4 py-4">
      <p className="text-sm text-ink-2">In the JARVIS app on your phone, enter this code. It works once.</p>
      <p
        className="font-mono text-3xl font-semibold tracking-[0.2em] text-ink"
        aria-label={`Pairing code ${pairing.code.split("").join(" ")}`}
      >
        {pairing.code}
      </p>
      <p className="text-xs text-muted" role="timer" aria-live="off">
        Expires in {formatCountdown(left)}
      </p>
      <p className="text-xs text-muted">
        The phone also needs this computer&apos;s address. Over USB run{" "}
        <code className="font-mono">adb reverse tcp:8040 tcp:8040</code> and use{" "}
        <code className="font-mono">http://127.0.0.1:8040</code>. Over Wi-Fi use an HTTPS address you have set up.
      </p>
      <div>
        <Button variant="ghost" onClick={onDone}>
          Done
        </Button>
      </div>
    </div>
  );
}

export function PhonesSection() {
  const list = useAsync(() => devices.list());
  const [pairing, setPairing] = useState<Pairing | null>(null);
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState<Device | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  const startPairing = async () => {
    setBusy(true);
    setError(null);
    try {
      setPairing(await devices.createPairing());
    } catch (e) {
      setError(e instanceof ApiError ? e : null);
    } finally {
      setBusy(false);
    }
  };

  const finishPairing = async () => {
    setPairing(null);
    await devices.cancelPairing().catch(() => undefined);
    await list.reload();
  };

  const remove = async () => {
    if (!removing) return;
    setBusy(true);
    setError(null);
    try {
      await devices.remove(removing.id);
      setRemoving(null);
      await list.reload();
    } catch (e) {
      setError(e instanceof ApiError ? e : null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-4">
      {error && <Alert requestId={error.requestId}>{error.message}</Alert>}
      {pairing ? (
        <PairingCode pairing={pairing} onDone={() => void finishPairing()} />
      ) : (
        <div>
          <Button onClick={() => void startPairing()} disabled={busy}>
            <Smartphone className="size-4" aria-hidden />
            Pair a phone
          </Button>
        </div>
      )}

      {list.status === "loading" && <Skeleton className="h-16" />}
      {list.status === "error" && <Alert requestId={list.error.requestId}>{list.error.message}</Alert>}
      {list.status === "ready" &&
        (list.data.length === 0 ? (
          <p className="text-sm text-muted">No phones paired yet.</p>
        ) : (
          <ul aria-label="Paired phones" className="divide-y divide-border rounded-[var(--radius-md)] border border-border">
            {list.data.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
                <div className="min-w-0">
                  <p className="flex items-center gap-2 text-sm text-ink">
                    {d.name}
                    <Badge>{d.platform === "ios" ? "iOS" : "Android"}</Badge>
                    {!d.active && <Badge tone="warning">Signed out</Badge>}
                  </p>
                  <p className="text-xs text-muted" title={absoluteTime(d.created_at)}>
                    Paired {relativeTime(d.created_at)}
                    {d.last_seen_at ? ` · last seen ${relativeTime(d.last_seen_at)}` : ""}
                  </p>
                </div>
                <Button variant="ghost" onClick={() => setRemoving(d)} aria-label={`Remove ${d.name}`}>
                  Remove
                </Button>
              </li>
            ))}
          </ul>
        ))}

      {removing && (
        <ConfirmDialog
          title={`Remove ${removing.name}?`}
          confirmLabel="Remove phone"
          busy={busy}
          onCancel={() => setRemoving(null)}
          onConfirm={() => void remove()}
        >
          The app on that phone is signed out at once. You can pair it again later with a new code.
        </ConfirmDialog>
      )}
    </div>
  );
}
