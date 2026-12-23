/**
 * Voice in the browser: recording, transcription, spoken replies and the wake-word stream.
 *
 * Privacy: the microphone is opened only while recording or while wake-word listening is switched on,
 * and every track is stopped the moment either ends ("hard mute" = stop the tracks, not just ignore them).
 * Audio goes only to this JARVIS server; nothing is stored.
 */
import { ApiError, api, getAccessToken, raw, refreshSession, toProblem } from "@/lib/api";

export type VoiceEngine = {
  id: "stt" | "tts" | "wake";
  name: string;
  installed: boolean;
  model_ready: boolean;
  ready: boolean;
  loaded: boolean;
  model: string;
  detail: string | null;
};

export type VoiceStatus = {
  engines: VoiceEngine[];
  wake_sample_rate: number;
  wake_frame_samples: number;
  max_upload_bytes: number;
  max_speak_chars: number;
};

export type Transcript = { text: string; language: string | null; duration_seconds: number };

async function withRefresh(path: string, init: RequestInit): Promise<Response> {
  let res = await raw(path, init);
  if (res.status === 401 && (await refreshSession())) res = await raw(path, init);
  if (!res.ok) throw new ApiError(await toProblem(res));
  return res;
}

export const voice = {
  status: () => api<VoiceStatus>("/api/v1/voice/status"),
  transcribe: async (audio: Blob): Promise<Transcript> => {
    const res = await withRefresh("/api/v1/voice/transcribe", {
      method: "POST",
      body: audio,
      headers: { "Content-Type": audio.type || "audio/webm" },
    });
    return (await res.json()) as Transcript;
  },
  speak: async (text: string, signal?: AbortSignal): Promise<Blob> => {
    const res = await withRefresh("/api/v1/voice/speak", {
      method: "POST",
      body: JSON.stringify({ text }),
      signal,
    });
    return res.blob();
  },
};

export const MAX_SPEAK_CHARS = 1000;

/** Turn a Markdown reply into something worth hearing: no code, no symbols, bounded length. */
export function speakableText(markdown: string, max = MAX_SPEAK_CHARS): string {
  let text = markdown
    .replace(/```[\s\S]*?```/g, " (code omitted) ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/^\s*[-*+]\s+/gm, "")
    .replace(/^\s*\d+\.\s+/gm, "")
    .replace(/^\s*>\s?/gm, "")
    .replace(/\|/g, " ")
    .replace(/[*_~]{1,3}([^*_~]+)[*_~]{1,3}/g, "$1")
    .replace(/https?:\/\/\S+/g, "link")
    .replace(/\s+/g, " ")
    .trim();
  if (text.length > max) {
    const cut = text.slice(0, max);
    const end = Math.max(cut.lastIndexOf(". "), cut.lastIndexOf("! "), cut.lastIndexOf("? "));
    text = end > max * 0.5 ? cut.slice(0, end + 1) : cut.replace(/\s+\S*$/, "") + "…";
  }
  return text;
}

const MIME_CANDIDATES = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/webm", "audio/mp4"];

export function pickMimeType(isSupported: (t: string) => boolean = (t) => MediaRecorder.isTypeSupported(t)): string {
  return MIME_CANDIDATES.find((t) => isSupported(t)) ?? "";
}

const MIC_KEY = "jarvis.mic-device";
export const micDevice = {
  get: (): string => (typeof localStorage === "undefined" ? "" : (localStorage.getItem(MIC_KEY) ?? "")),
  set: (id: string) => (id ? localStorage.setItem(MIC_KEY, id) : localStorage.removeItem(MIC_KEY)),
};

export function micConstraints(deviceId = micDevice.get()): MediaStreamConstraints {
  return {
    audio: {
      ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
      channelCount: 1,
    },
  };
}

export async function openMic(): Promise<MediaStream> {
  try {
    return await navigator.mediaDevices.getUserMedia(micConstraints());
  } catch (err) {
    // A saved device that was unplugged: fall back to the default microphone once.
    if (err instanceof DOMException && err.name === "OverconstrainedError" && micDevice.get()) {
      micDevice.set("");
      return navigator.mediaDevices.getUserMedia(micConstraints(""));
    }
    throw err;
  }
}

export function micErrorMessage(err: unknown): string {
  if (err instanceof DOMException) {
    if (err.name === "NotAllowedError" || err.name === "SecurityError")
      return "Microphone access is blocked. Allow it for this site in your browser's address bar, then try again.";
    if (err.name === "NotFoundError" || err.name === "OverconstrainedError") return "No microphone was found.";
    if (err.name === "NotReadableError") return "The microphone is in use by another app.";
  }
  if (typeof MediaRecorder === "undefined") return "This browser cannot record audio.";
  return "The microphone could not be started.";
}

export const MAX_RECORDING_MS = 60_000;
/** Shorter than this is almost always an accidental tap, not speech. */
export const MIN_RECORDING_MS = 500;

/**
 * One recording. `stop()` resolves with the audio. Optional end-of-speech detection stops by itself
 * after speech followed by `silenceMs` of quiet (used after the wake word, when there is no button).
 */
export class Recording {
  private recorder: MediaRecorder;
  private chunks: Blob[] = [];
  private done: Promise<Blob>;
  private timers: number[] = [];
  private audioCtx: AudioContext | null = null;
  private startedAt = performance.now();

  /** How long the microphone has been recording, in milliseconds. */
  get elapsedMs(): number {
    return performance.now() - this.startedAt;
  }

  constructor(
    private stream: MediaStream,
    opts: { autoStop?: { silenceMs: number; maxMs: number }; onAutoStop?: () => void } = {},
  ) {
    const mimeType = pickMimeType();
    this.recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
    this.recorder.ondataavailable = (e) => e.data.size && this.chunks.push(e.data);
    this.done = new Promise((resolve) => {
      this.recorder.onstop = () => {
        this.release();
        resolve(new Blob(this.chunks, { type: (this.recorder.mimeType || mimeType || "audio/webm").split(";")[0] }));
      };
    });
    this.recorder.start(250);
    const maxMs = opts.autoStop?.maxMs ?? MAX_RECORDING_MS;
    this.timers.push(window.setTimeout(() => this.finish(opts.onAutoStop), maxMs));
    if (opts.autoStop) this.watchSilence(opts.autoStop.silenceMs, opts.onAutoStop);
  }

  private watchSilence(silenceMs: number, onAutoStop?: () => void) {
    try {
      this.audioCtx = new AudioContext();
      const analyser = this.audioCtx.createAnalyser();
      analyser.fftSize = 1024;
      this.audioCtx.createMediaStreamSource(this.stream).connect(analyser);
      const buf = new Float32Array(analyser.fftSize);
      let heard = false;
      let quietSince = performance.now();
      const tick = window.setInterval(() => {
        analyser.getFloatTimeDomainData(buf);
        const rms = Math.sqrt(buf.reduce((s, v) => s + v * v, 0) / buf.length);
        const now = performance.now();
        if (rms > 0.02) {
          heard = true;
          quietSince = now;
        } else if (heard && now - quietSince > silenceMs) {
          this.finish(onAutoStop);
        }
      }, 100);
      this.timers.push(tick);
    } catch {
      // No Web Audio: the max-duration timer still ends the recording.
    }
  }

  private finish(cb?: () => void) {
    if (this.recorder.state === "inactive") return;
    this.recorder.stop();
    cb?.();
  }

  stop(): Promise<Blob> {
    if (this.recorder.state !== "inactive") this.recorder.stop();
    return this.done;
  }

  cancel(): void {
    this.recorder.ondataavailable = null;
    if (this.recorder.state !== "inactive") this.recorder.stop();
    else this.release();
  }

  private release() {
    for (const t of this.timers) {
      window.clearTimeout(t);
      window.clearInterval(t);
    }
    this.timers = [];
    void this.audioCtx?.close().catch(() => undefined);
    this.audioCtx = null;
    for (const track of this.stream.getTracks()) track.stop();
  }
}

/** Plays spoken replies one at a time; `stop()` cuts speech off at once (barge-in). */
export class SpeechPlayer {
  private audio: HTMLAudioElement | null = null;
  private url: string | null = null;
  private abort: AbortController | null = null;

  async say(text: string, onStart?: () => void): Promise<void> {
    this.stop();
    const spoken = speakableText(text);
    if (!spoken) return;
    const abort = new AbortController();
    this.abort = abort;
    const blob = await voice.speak(spoken, abort.signal);
    if (abort.signal.aborted) return;
    this.url = URL.createObjectURL(blob);
    const audio = new Audio(this.url);
    this.audio = audio;
    await new Promise<void>((resolve, reject) => {
      audio.onended = () => resolve();
      audio.onpause = () => resolve();
      audio.onerror = () => reject(new Error("Playback failed"));
      abort.signal.addEventListener("abort", () => resolve(), { once: true });
      audio.play().then(onStart, reject);
    }).finally(() => {
      if (this.audio === audio) this.cleanup();
    });
  }

  stop(): void {
    this.abort?.abort();
    this.abort = null;
    this.audio?.pause();
    this.cleanup();
  }

  private cleanup() {
    if (this.audio) {
      this.audio.onpause = null;
      this.audio.src = "";
    }
    this.audio = null;
    if (this.url) URL.revokeObjectURL(this.url);
    this.url = null;
  }
}

export type WakeCallbacks = { onReady?: () => void; onWake: () => void; onClose: (reason: string) => void };

/** Streams 16 kHz PCM to the server's wake-word detector. The worklet does the resampling. */
export class WakeListener {
  private ws: WebSocket | null = null;
  private stream: MediaStream | null = null;
  private ctx: AudioContext | null = null;
  private closed = false;

  constructor(private cb: WakeCallbacks) {}

  async start(): Promise<void> {
    let token = getAccessToken();
    if (!token) token = (await refreshSession())?.access_token ?? null;
    if (!token) throw new Error("Not signed in");
    this.stream = await openMic();
    if (this.closed) return this.release();
    this.ctx = new AudioContext();
    await this.ctx.audioWorklet.addModule("/audio/pcm16-worklet.js");
    if (this.closed) return this.release();
    const node = new AudioWorkletNode(this.ctx, "pcm16-downsampler", { processorOptions: { targetRate: 16000 } });
    this.ctx.createMediaStreamSource(this.stream).connect(node);

    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${location.host}/api/v1/voice/wake`);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    let ready = false;
    ws.onopen = () => ws.send(JSON.stringify({ type: "auth", token }));
    ws.onmessage = (e) => {
      if (typeof e.data !== "string") return;
      const msg = JSON.parse(e.data) as { type: string };
      if (msg.type === "ready") {
        ready = true;
        this.cb.onReady?.();
      } else if (msg.type === "wake") this.cb.onWake();
    };
    ws.onclose = (e) => {
      const reason =
        e.code === 4401
          ? "Sign-in expired."
          : e.code === 4503
            ? e.reason || "Wake word is not available."
            : e.code === 4403
              ? "Connection refused."
              : "Connection closed.";
      this.release();
      if (!this.closed) this.cb.onClose(reason);
    };
    node.port.onmessage = (e: MessageEvent<ArrayBuffer>) => {
      if (ready && ws.readyState === WebSocket.OPEN && ws.bufferedAmount < 64_000) ws.send(e.data);
    };
  }

  stop(): void {
    this.closed = true;
    this.ws?.close(1000);
    this.release();
  }

  private release() {
    for (const track of this.stream?.getTracks() ?? []) track.stop();
    this.stream = null;
    void this.ctx?.close().catch(() => undefined);
    this.ctx = null;
  }
}
