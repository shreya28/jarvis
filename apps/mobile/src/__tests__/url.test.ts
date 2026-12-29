import { checkServerUrl } from "../api/url";

describe("checkServerUrl", () => {
  it("accepts loopback and the emulator alias over http, trimming slashes", () => {
    expect(checkServerUrl(" http://127.0.0.1:8040/ ")).toEqual({ ok: true, url: "http://127.0.0.1:8040" });
    expect(checkServerUrl("http://localhost:8040")).toEqual({ ok: true, url: "http://localhost:8040" });
    expect(checkServerUrl("http://10.0.2.2:8040")).toEqual({ ok: true, url: "http://10.0.2.2:8040" });
  });
  it("refuses plain http to any other address", () => {
    const r = checkServerUrl("http://192.168.1.20:8040");
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.reason).toMatch(/https/);
    expect(checkServerUrl("http://jarvis.example.com").ok).toBe(false);
    expect(checkServerUrl("http://127.0.0.1.example.com").ok).toBe(false);
  });
  it("accepts https anywhere and keeps a path prefix", () => {
    expect(checkServerUrl("https://jarvis.example.com/base/")).toEqual({ ok: true, url: "https://jarvis.example.com/base" });
  });
  it("refuses other schemes, credentials, queries and junk", () => {
    expect(checkServerUrl("ftp://127.0.0.1").ok).toBe(false);
    expect(checkServerUrl("https://me:pw@jarvis.example.com").ok).toBe(false);
    expect(checkServerUrl("https://jarvis.example.com/?x=1").ok).toBe(false);
    expect(checkServerUrl("not a url").ok).toBe(false);
    expect(checkServerUrl("").ok).toBe(false);
  });
});
