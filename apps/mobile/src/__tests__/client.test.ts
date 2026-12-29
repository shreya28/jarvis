import { ApiClient, ApiError, OfflineError, pairDevice, unpairDevice, type TokenStore } from "../api/client";
import { endpoints } from "../api/endpoints";

const json = (status: number, body: unknown) =>
  new Response(status === 204 ? null : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

function memoryStore(initial: string | null): TokenStore & { value: string | null } {
  const s = {
    value: initial,
    getRefresh: async () => s.value,
    setRefresh: async (t: string | null) => {
      s.value = t;
    },
  };
  return s;
}

const tokens = (n: number) => ({
  access_token: `access-${n}`,
  token_type: "bearer",
  expires_in: 900,
  refresh_token: `refresh-${n}`,
  device_id: "d1",
  user: { id: "u", email: "owner@example.com", display_name: "Owner", role: "owner" },
});

describe("ApiClient", () => {
  it("refreshes once for many concurrent expired calls and stores the rotated token", async () => {
    const store = memoryStore("refresh-0");
    let refreshCalls = 0;
    const fetchImpl = jest.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/devices/refresh")) {
        refreshCalls += 1;
        expect(JSON.parse(String(init?.body))).toEqual({ refresh_token: "refresh-0" });
        return json(200, tokens(1));
      }
      const auth = new Headers(init?.headers).get("Authorization");
      return auth === "Bearer access-1" ? json(200, { ok: true }) : json(401, { detail: "expired" });
    });
    const client = new ApiClient("http://127.0.0.1:8040", store, fetchImpl);
    client.setAccessToken("access-old");
    const results = await Promise.all([1, 2, 3].map(() => client.request<{ ok: boolean }>("/api/v1/x")));
    expect(results.every((r) => r.ok)).toBe(true);
    expect(refreshCalls).toBe(1);
    expect(store.value).toBe("refresh-1");
  });

  it("signs out and forgets the token when the server ends the device", async () => {
    const store = memoryStore("refresh-0");
    const onSignedOut = jest.fn();
    const fetchImpl = jest.fn(async (url: string) =>
      url.endsWith("/devices/refresh") ? json(401, { detail: "This device was removed." }) : json(401, {}),
    );
    const client = new ApiClient("http://127.0.0.1:8040", store, fetchImpl, onSignedOut);
    await expect(client.request("/api/v1/x")).rejects.toBeInstanceOf(ApiError);
    expect(onSignedOut).toHaveBeenCalled();
    expect(store.value).toBeNull();
  });

  it("never signs out because the computer is unreachable", async () => {
    const store = memoryStore("refresh-0");
    const onSignedOut = jest.fn();
    const fetchImpl = jest.fn(async () => {
      throw new TypeError("Network request failed");
    });
    const client = new ApiClient("http://127.0.0.1:8040", store, fetchImpl, onSignedOut);
    await expect(client.request("/api/v1/x")).rejects.toBeInstanceOf(OfflineError);
    expect(onSignedOut).not.toHaveBeenCalled();
    expect(store.value).toBe("refresh-0");
  });

  it("turns problem details into readable errors", async () => {
    const client = new ApiClient("http://h", memoryStore("r"), jest.fn(async () => json(429, { detail: "Too many messages." })));
    client.setAccessToken("a");
    await expect(client.request("/api/v1/x")).rejects.toThrow("Too many messages.");
  });
});

describe("pairing", () => {
  it("sends the code, name and platform, and reports the server's reason on failure", async () => {
    const ok = jest.fn(async () => json(201, tokens(1)));
    await expect(pairDevice(ok, "http://127.0.0.1:8040", { code: "ABCDE-FGHJK", name: "Pixel", platform: "android" })).resolves.toMatchObject({
      refresh_token: "refresh-1",
    });
    expect(ok).toHaveBeenCalledWith("http://127.0.0.1:8040/api/v1/devices/pair", expect.objectContaining({ method: "POST" }));
    const bad = jest.fn(async () => json(401, { detail: "That pairing code is wrong or has expired." }));
    await expect(pairDevice(bad, "http://h", { code: "X", name: "P", platform: "ios" })).rejects.toThrow("wrong or has expired");
  });

  it("unpairs with the stored token directly and survives being offline", async () => {
    const fetchImpl = jest.fn(async () => json(204, null));
    await unpairDevice(fetchImpl, "http://h", "refresh-9");
    expect(fetchImpl).toHaveBeenCalledWith("http://h/api/v1/devices/unpair", expect.objectContaining({ body: JSON.stringify({ refresh_token: "refresh-9" }) }));
    await expect(unpairDevice(jest.fn(async () => Promise.reject(new Error("offline"))), "http://h", "t")).resolves.toBeUndefined();
  });
});

describe("chat stream", () => {
  function streamOf(chunks: string[]): Response {
    const enc = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        chunks.forEach((c) => controller.enqueue(enc.encode(c)));
        controller.close();
      },
    });
    return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
  }

  it("streams deltas and resolves with the saved reply", async () => {
    const fetchImpl = jest.fn(async () =>
      streamOf([
        'event: meta\ndata: {"conversation_id":"c1","title":"Water"}\n\n',
        'event: delta\ndata: {"text":"Rain"}\n\nevent: del',
        'ta\ndata: {"text":"water"}\n\n',
        'event: done\ndata: {"message":{"id":"m1","role":"assistant","content":"Rainwater","status":"complete","error":null}}\n\n',
      ]),
    );
    const client = new ApiClient("http://h", memoryStore("r"), fetchImpl);
    client.setAccessToken("a");
    const deltas: string[] = [];
    const onMeta = jest.fn();
    const final = await endpoints(client).conversations.send("c1", "hi", { onDelta: (d) => deltas.push(d), onMeta });
    expect(deltas.join("")).toBe("Rainwater");
    expect(onMeta).toHaveBeenCalledWith(expect.objectContaining({ title: "Water" }));
    expect(final).toMatchObject({ id: "m1", content: "Rainwater" });
  });

  it("reports a cut-off reply instead of pretending it finished", async () => {
    const client = new ApiClient("http://h", memoryStore("r"), jest.fn(async () => streamOf(['event: delta\ndata: {"text":"Ra"}\n\n'])));
    client.setAccessToken("a");
    await expect(endpoints(client).conversations.send("c1", "hi", { onDelta: () => undefined })).rejects.toThrow("cut off");
  });
});
