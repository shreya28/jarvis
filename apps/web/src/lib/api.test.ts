import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, auth, getAccessToken, refreshSession, setAccessToken, system } from "@/lib/api";

const user = { id: "u1", email: "owner@example.com", display_name: "Owner", role: "owner", created_at: "2026-12-23T00:00:00Z" };
const tokens = (t: string) => ({ access_token: t, token_type: "bearer", expires_in: 900, user });

function json(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } });
}

describe("api client", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
    setAccessToken(null);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("sends the bearer token and same-origin credentials", async () => {
    setAccessToken("abc");
    fetchMock.mockResolvedValueOnce(json(200, { ok: true }));
    await api("/api/v1/thing");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/thing");
    expect(new Headers(init?.headers).get("Authorization")).toBe("Bearer abc");
    expect(init?.credentials).toBe("same-origin");
  });

  it("turns problem+json into ApiError with request id and field errors", async () => {
    fetchMock.mockResolvedValueOnce(
      json(422, {
        type: "https://jarvis.local/problems/validation-error",
        title: "Validation failed",
        status: 422,
        detail: "One or more fields are invalid.",
        request_id: "req-123",
        errors: [{ field: "email", message: "bad" }],
      }),
    );
    const err = (await api("/api/v1/x").catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(422);
    expect(err.problem.request_id).toBe("req-123");
    expect(err.problem.errors).toEqual([{ field: "email", message: "bad" }]);
  });

  it("reports an unreachable API clearly", async () => {
    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    const err = (await api("/api/v1/x").catch((e: unknown) => e)) as ApiError;
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(0);
    expect(err.message).toMatch(/not reachable/);
  });

  it("refreshes once on 401 and retries the request", async () => {
    setAccessToken("expired");
    fetchMock
      .mockResolvedValueOnce(json(401, { status: 401, title: "Authentication required", detail: "expired" }))
      .mockResolvedValueOnce(json(200, tokens("fresh")))
      .mockResolvedValueOnce(json(200, { value: 42 }));
    const result = await api<{ value: number }>("/api/v1/data");
    expect(result.value).toBe(42);
    expect(getAccessToken()).toBe("fresh");
    expect(fetchMock.mock.calls[1][0]).toBe("/api/v1/auth/refresh");
    expect(new Headers(fetchMock.mock.calls[2][1]?.headers).get("Authorization")).toBe("Bearer fresh");
  });

  it("shares a single refresh between concurrent callers", async () => {
    let resolve!: (r: Response) => void;
    fetchMock.mockImplementationOnce(() => new Promise<Response>((r) => (resolve = r)));
    const a = refreshSession();
    const b = refreshSession();
    resolve(json(200, tokens("t1")));
    const [ra, rb] = await Promise.all([a, b]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(ra?.access_token).toBe("t1");
    expect(rb).toBe(ra);
  });

  it("returns null from refresh when there is no session cookie (204)", async () => {
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
    expect(await refreshSession()).toBeNull();
  });

  it("returns null from refresh when the session has ended (401)", async () => {
    setAccessToken("old");
    fetchMock.mockResolvedValueOnce(json(401, { status: 401, title: "x", detail: "x" }));
    expect(await refreshSession()).toBeNull();
    expect(getAccessToken()).toBeNull();
  });

  it("login stores the access token; logout clears it even if the call fails", async () => {
    fetchMock.mockResolvedValueOnce(json(200, tokens("tok")));
    await auth.login("owner@example.com", "pw");
    expect(getAccessToken()).toBe("tok");
    fetchMock.mockRejectedValueOnce(new TypeError("offline"));
    await expect(auth.logout()).rejects.toBeInstanceOf(ApiError);
    expect(getAccessToken()).toBeNull();
  });

  it("treats a 503 readiness response as a degraded status, not an exception", async () => {
    fetchMock.mockResolvedValueOnce(
      json(503, { status: "degraded", version: "0.1.0", checks: [{ name: "redis", status: "down" }] }),
    );
    const r = await system.readiness();
    expect(r.status).toBe("degraded");
  });
});
