import type { DeviceTokens } from "./types";

/** Where the device refresh token lives (the platform keystore in the app; memory in tests). */
export interface TokenStore {
  getRefresh(): Promise<string | null>;
  setRefresh(token: string | null): Promise<void>;
}

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly requestId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** The server could not be reached at all (off, wrong address, USB cable out). Never signs the phone out. */
export class OfflineError extends Error {
  constructor(message = "Can't reach JARVIS. Check the computer is on and the phone can reach it.") {
    super(message);
    this.name = "OfflineError";
  }
}

async function problemMessage(res: Response): Promise<ApiError> {
  let message = `Request failed (${res.status}).`;
  try {
    const body = (await res.json()) as { detail?: unknown; title?: unknown };
    if (typeof body.detail === "string") message = body.detail;
    else if (Array.isArray(body.detail)) message = "Some details were not accepted. Check them and try again.";
    else if (typeof body.title === "string") message = body.title;
  } catch {
    // not JSON
  }
  return new ApiError(res.status, message, res.headers.get("x-request-id") ?? undefined);
}

export async function pairDevice(
  fetchImpl: FetchLike,
  baseUrl: string,
  body: { code: string; name: string; platform: "android" | "ios" },
): Promise<DeviceTokens> {
  let res: Response;
  try {
    res = await fetchImpl(`${baseUrl}/api/v1/devices/pair`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new OfflineError();
  }
  if (!res.ok) throw await problemMessage(res);
  return (await res.json()) as DeviceTokens;
}

/**
 * The phone signs itself out. Sent with the stored refresh token directly (never through ApiClient, whose
 * refresh would rotate the token first). The server answers the same for unknown tokens.
 */
export async function unpairDevice(fetchImpl: FetchLike, baseUrl: string, refreshToken: string): Promise<void> {
  try {
    await fetchImpl(`${baseUrl}/api/v1/devices/unpair`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
  } catch {
    // Offline: the token is deleted from the phone anyway, and the owner can remove it in Settings.
  }
}

/**
 * Calls the JARVIS API with the device's short-lived access token, refreshing it (once, shared by concurrent
 * callers) when it expires. Refresh tokens rotate on every use; presenting an old one ends the device, so
 * there must only ever be one refresh in flight.
 */
export class ApiClient {
  private access: string | null = null;
  private refreshing: Promise<boolean> | null = null;

  constructor(
    readonly baseUrl: string,
    private readonly store: TokenStore,
    private readonly fetchImpl: FetchLike,
    private readonly onSignedOut: () => void = () => undefined,
  ) {}

  setAccessToken(token: string | null): void {
    this.access = token;
  }

  /** True when a new access token was obtained; false when the device is no longer paired. */
  refresh(): Promise<boolean> {
    if (!this.refreshing) {
      this.refreshing = this.doRefresh().finally(() => {
        this.refreshing = null;
      });
    }
    return this.refreshing;
  }

  private async doRefresh(): Promise<boolean> {
    const token = await this.store.getRefresh();
    if (!token) {
      this.signedOut();
      return false;
    }
    let res: Response;
    try {
      res = await this.fetchImpl(`${this.baseUrl}/api/v1/devices/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ refresh_token: token }),
      });
    } catch {
      throw new OfflineError();
    }
    if (res.status === 401) {
      await this.store.setRefresh(null);
      this.signedOut();
      return false;
    }
    if (!res.ok) throw await problemMessage(res);
    const body = (await res.json()) as DeviceTokens;
    await this.store.setRefresh(body.refresh_token);
    this.access = body.access_token;
    return true;
  }

  private signedOut(): void {
    this.access = null;
    this.onSignedOut();
  }

  /** A raw response (streams, audio). Retries once after a refresh when the access token has expired. */
  async raw(path: string, init: RequestInit = {}, retry = true): Promise<Response> {
    if (!this.access && retry) {
      if (!(await this.refresh())) throw new ApiError(401, "This phone is no longer paired.");
    }
    const headers = new Headers(init.headers);
    if (this.access) headers.set("Authorization", `Bearer ${this.access}`);
    let res: Response;
    try {
      res = await this.fetchImpl(`${this.baseUrl}${path}`, { ...init, headers });
    } catch {
      throw new OfflineError();
    }
    if (res.status === 401 && retry) {
      if (await this.refresh()) return this.raw(path, init, false);
      throw new ApiError(401, "This phone is no longer paired.");
    }
    return res;
  }

  async request<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
    const { json, ...rest } = init;
    const headers = new Headers(rest.headers);
    headers.set("Accept", "application/json");
    if (json !== undefined) headers.set("Content-Type", "application/json");
    const res = await this.raw(path, {
      ...rest,
      headers,
      body: json !== undefined ? JSON.stringify(json) : rest.body,
    });
    if (!res.ok) throw await problemMessage(res);
    if (res.status === 204) return undefined as T;
    return (await res.json()) as T;
  }
}
