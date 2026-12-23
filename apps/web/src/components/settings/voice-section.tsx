"use client";

import { useCallback, useEffect, useId, useState } from "react";
import { Mic, Volume2 } from "lucide-react";
import { Alert, Badge, Button, Segmented, Skeleton, Switch } from "@/components/ui";
import { ApiError, type UserSettings } from "@/lib/api";
import { micDevice, micErrorMessage, openMic, voice, type VoiceStatus } from "@/lib/voice";
import { useVoice, type VoicePrefs } from "@/lib/voice-context";

function EngineList({ status }: { status: VoiceStatus | null | "error" }) {
  if (status === null) return <Skeleton className="h-20" />;
  if (status === "error") return <Alert>Voice status could not be loaded.</Alert>;
  return (
    <ul className="divide-y divide-border rounded-[var(--radius-md)] border border-border">
      {status.engines.map((e) => (
        <li key={e.id} className="flex flex-wrap items-start justify-between gap-2 px-3 py-2.5">
          <div className="min-w-0">
            <p className="text-sm text-ink">{e.name}</p>
            <p className="font-mono text-[11px] break-all text-muted">{e.model}</p>
            {e.detail && <p className="mt-1 text-[12px] break-words text-muted">{e.detail}</p>}
          </div>
          <Badge tone={e.ready ? "success" : "warning"}>{e.ready ? "Ready" : "Not ready"}</Badge>
        </li>
      ))}
    </ul>
  );
}

function MicrophonePicker() {
  const id = useId();
  const [devices, setDevices] = useState<MediaDeviceInfo[] | null>(null);
  const [selected, setSelected] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!navigator.mediaDevices?.enumerateDevices) {
      setDevices([]);
      return;
    }
    const all = await navigator.mediaDevices.enumerateDevices();
    setDevices(all.filter((d) => d.kind === "audioinput"));
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- read the per-browser choice once
    setSelected(micDevice.get());
    void load();
  }, [load]);

  const allow = async () => {
    setError(null);
    try {
      const stream = await openMic();
      for (const t of stream.getTracks()) t.stop(); // only needed to reveal device names
      await load();
    } catch (err) {
      setError(micErrorMessage(err));
    }
  };

  const labelled = devices?.some((d) => d.label) ?? false;
  return (
    <div className="space-y-2">
      <label htmlFor={id} className="text-sm font-medium text-ink">
        Microphone
      </label>
      <p className="text-[13px] text-muted">Saved in this browser only.</p>
      <div className="flex flex-wrap items-center gap-2">
        <select
          id={id}
          value={selected}
          onChange={(e) => {
            setSelected(e.target.value);
            micDevice.set(e.target.value);
          }}
          className="h-9 max-w-full min-w-0 rounded-[var(--radius-md)] border border-border bg-surface px-2 text-sm text-ink"
        >
          <option value="">System default</option>
          {devices
            ?.filter((d) => d.deviceId && d.deviceId !== "default")
            .map((d, i) => (
              <option key={d.deviceId} value={d.deviceId}>
                {d.label || `Microphone ${i + 1}`}
              </option>
            ))}
        </select>
        {!labelled && (
          <Button type="button" variant="outline" className="h-9" onClick={() => void allow()}>
            <Mic className="size-4" aria-hidden /> Show microphone names
          </Button>
        )}
      </div>
      {error && <Alert>{error}</Alert>}
    </div>
  );
}

export function VoiceSection({
  value,
  onSave,
}: {
  value: Pick<UserSettings, "speak_replies" | "voice_auto_send" | "wake_word_enabled">;
  onSave: (changes: Partial<VoicePrefs>) => Promise<boolean>;
}) {
  const vox = useVoice();
  const [status, setStatus] = useState<VoiceStatus | null | "error">(null);
  const [testError, setTestError] = useState<string | null>(null);
  const [testing, setTesting] = useState(false);

  useEffect(() => {
    voice
      .status()
      .then(setStatus)
      .catch(() => setStatus("error"));
  }, []);

  const ready = (id: string) => status !== null && status !== "error" && !!status.engines.find((e) => e.id === id)?.ready;

  const save = async (changes: Partial<VoicePrefs>) => {
    if (await onSave(changes)) vox.setPrefs(changes);
  };

  const test = async () => {
    setTestError(null);
    setTesting(true);
    try {
      await vox.speak("Hello. This is how I sound when I read replies aloud.");
    } catch (e) {
      setTestError(e instanceof ApiError ? e.message : "Playback failed.");
    } finally {
      setTesting(false);
    }
  };

  return (
    <>
      <EngineList status={status} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <span className="text-sm font-medium text-ink">Read replies aloud</span>
        <Segmented
          label="Read replies aloud"
          value={value.speak_replies}
          onChange={(v) => void save({ speak_replies: v })}
          options={[
            { value: "voice", label: "When I speak" },
            { value: "always", label: "Always" },
            { value: "never", label: "Never" },
          ]}
        />
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="outline" onClick={() => void test()} loading={testing} disabled={!ready("tts")}>
          <Volume2 className="size-4" aria-hidden /> Test voice
        </Button>
        {vox.speaking && (
          <Button type="button" variant="ghost" onClick={vox.stopSpeaking}>
            Stop
          </Button>
        )}
      </div>
      {testError && <Alert>{testError}</Alert>}
      <Switch
        label="Send as soon as I stop talking"
        description="Off: what you said is placed in the message box so you can edit it first."
        checked={value.voice_auto_send}
        onChange={(v) => void save({ voice_auto_send: v })}
      />
      <Switch
        label="Wake word “Hey JARVIS”"
        description="While on, this tab streams microphone audio to your JARVIS server to listen for the wake word, and a red “Mic on” badge stays visible. Uses noticeable memory and CPU."
        checked={value.wake_word_enabled}
        disabled={!ready("wake") && !value.wake_word_enabled}
        onChange={(v) => void save({ wake_word_enabled: v })}
      />
      {value.wake_word_enabled && vox.wake.state === "error" && (
        <Alert>
          Wake word stopped: {vox.wake.message}{" "}
          <button type="button" className="underline" onClick={vox.resumeWake}>
            Try again
          </button>
        </Alert>
      )}
      <MicrophonePicker />
    </>
  );
}
