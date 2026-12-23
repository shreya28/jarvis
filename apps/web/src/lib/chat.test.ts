import { describe, expect, it } from "vitest";
import { formatModel, SseParser } from "@/lib/chat";
import { providerState } from "@/components/settings/models-section";

describe("SseParser", () => {
  it("parses events split across arbitrary chunks", () => {
    const p = new SseParser();
    const wire = 'event: delta\ndata: {"text":"Hel"}\n\nevent: delta\ndata: {"text":"lo"}\n\nevent: done\ndata: {"message":{"id":"1"}}\n\n';
    const out = [];
    for (let i = 0; i < wire.length; i += 7) out.push(...p.push(wire.slice(i, i + 7)));
    expect(out.map((e) => e.event)).toEqual(["delta", "delta", "done"]);
    expect(out.slice(0, 2).map((e) => (e.data as { text: string }).text).join("")).toBe("Hello");
  });

  it("handles CRLF and ignores malformed or empty blocks", () => {
    const p = new SseParser();
    const out = p.push('event: delta\r\ndata: {"text":"a"}\r\n\r\n: comment\n\nevent: delta\ndata: {broken\n\n');
    expect(out).toHaveLength(1);
  });

  it("keeps an incomplete trailing event buffered", () => {
    const p = new SseParser();
    expect(p.push('event: delta\ndata: {"text":"x"}\n')).toEqual([]);
    expect(p.push("\n")).toHaveLength(1);
  });
});

describe("formatModel", () => {
  it("puts the model first and keeps colons in model names", () => {
    expect(formatModel("ollama:granite4.1:3b")).toBe("granite4.1:3b · ollama");
    expect(formatModel(null)).toBe("unknown model");
  });
});

describe("providerState", () => {
  const base = { id: "gemini" as const, name: "Gemini", local: false, error: null };
  it("never reports an unconfigured provider as available", () => {
    expect(providerState({ ...base, configured: false, reachable: null, models: [] }).tone).toBe("off");
    expect(providerState({ ...base, configured: true, reachable: false, models: [] }).label).toBe("Not reachable");
    expect(providerState({ ...base, configured: true, reachable: true, models: [] }).tone).toBe("bad");
    expect(providerState({ ...base, configured: true, reachable: true, models: ["a"] }).label).toBe("1 model available");
  });
});
