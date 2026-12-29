import { fetch as expoFetch } from "expo/fetch";
import type { FetchLike } from "../api/client";

/** Expo's fetch streams response bodies (needed for chat replies) and sends binary bodies (voice). */
export const fetchImpl: FetchLike = (input, init) => expoFetch(input, init as never) as unknown as Promise<Response>;
