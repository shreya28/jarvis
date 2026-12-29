import { parseSse } from "../api/sse";

describe("parseSse", () => {
  it("parses complete events and keeps the unfinished tail", () => {
    const { events, rest } = parseSse('event: delta\ndata: {"text":"Hel"}\n\nevent: delta\ndata: {"text":"lo"}\n\nevent: do');
    expect(events).toEqual([
      { event: "delta", data: { text: "Hel" } },
      { event: "delta", data: { text: "lo" } },
    ]);
    expect(rest).toBe("event: do");
  });
  it("handles CRLF, comments, multi-line data and non-JSON data", () => {
    const { events } = parseSse(": ping\r\n\r\nevent: note\r\ndata: one\r\ndata: two\r\n\r\n");
    expect(events).toEqual([{ event: "note", data: "one\ntwo" }]);
  });
  it("reassembles events split across chunks", () => {
    const chunks = ["event: delta\nda", 'ta: {"text":"a"}\n', "\nevent: done\ndata: {}\n\n"];
    let buffer = "";
    const seen: string[] = [];
    for (const c of chunks) {
      const r = parseSse(buffer + c);
      buffer = r.rest;
      r.events.forEach((e) => seen.push(e.event));
    }
    expect(seen).toEqual(["delta", "done"]);
  });
});
