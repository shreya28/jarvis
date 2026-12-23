import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { pickMimeType, speakableText } from "@/lib/voice";

describe("speakableText", () => {
  it("strips markdown so it reads naturally", () => {
    const md = "## Plan\n\n- **Call** the [bank](https://x.test)\n- Use `ls`\n\n```py\nprint(1)\n```\n> quoted";
    expect(speakableText(md)).toBe("Plan Call the bank Use ls (code omitted) quoted");
  });

  it("replaces bare links and table pipes", () => {
    expect(speakableText("See https://example.com/a?b=1 | done")).toBe("See link done");
  });

  it("cuts long text at a sentence boundary", () => {
    const text = "First sentence here. ".repeat(80);
    const out = speakableText(text, 200);
    expect(out.length).toBeLessThanOrEqual(200);
    expect(out.endsWith(".")).toBe(true);
  });

  it("cuts at a word with an ellipsis when there is no sentence end", () => {
    const out = speakableText("word ".repeat(100), 50);
    expect(out.endsWith("…")).toBe(true);
    expect(out.length).toBeLessThanOrEqual(51);
  });
});

describe("pickMimeType", () => {
  it("prefers Opus in WebM, then falls back", () => {
    expect(pickMimeType(() => true)).toBe("audio/webm;codecs=opus");
    expect(pickMimeType((t) => t === "audio/mp4")).toBe("audio/mp4");
    expect(pickMimeType(() => false)).toBe("");
  });
});

describe("pcm16 worklet downsampler", () => {
  const src = readFileSync(join(process.cwd(), "public/audio/pcm16-worklet.js"), "utf8");
  const createDownsampler = new Function(`${src}; return createDownsampler;`)() as (
    inRate: number,
    outRate: number,
    frame: number,
  ) => (input: Float32Array, emit: (b: ArrayBuffer) => void) => void;

  it("turns 48 kHz float audio into 16 kHz int16 frames", () => {
    const push = createDownsampler(48000, 16000, 1280);
    const frames: Int16Array[] = [];
    // 0.25 s of a constant half-scale signal, delivered in 128-sample render quanta.
    const quantum = new Float32Array(128).fill(0.5);
    for (let i = 0; i < 12000 / 128; i++) push(quantum, (b) => frames.push(new Int16Array(b)));
    expect(frames.length).toBe(3); // 12000 / 3 = 4000 output samples → 3 full frames of 1280
    for (const f of frames) {
      expect(f.length).toBe(1280);
      expect(f.every((v) => Math.abs(v - 16383) <= 1)).toBe(true);
    }
  });

  it("clips out-of-range input and handles non-integer ratios", () => {
    const push = createDownsampler(44100, 16000, 1280);
    const out: Int16Array[] = [];
    for (let i = 0; i < 40; i++) push(new Float32Array(128).fill(-2), (b) => out.push(new Int16Array(b)));
    expect(out.length).toBe(1); // 5120 * 16000/44100 ≈ 1857 samples → 1 frame
    expect(out[0]!.every((v) => v === -32768)).toBe(true);
  });
});
