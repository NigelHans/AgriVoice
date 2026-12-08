/**
 * Offline copies of the last prices and forecast, so Market and Weather still show something
 * without signal. Each key holds `{ savedAt: ISO time, data }` in AsyncStorage.
 * A missing or unreadable copy reads as null; it is only ever replaced by a newer good response.
 */
import AsyncStorage from "@react-native-async-storage/async-storage";

export const CACHE_KEYS = {
  prices: "agrivoice_cache_prices",
  weather: "agrivoice_cache_weather",
} as const;

export type Cached<T> = { savedAt: string; data: T };

export async function loadCached<T>(key: string, isValid: (data: unknown) => data is T): Promise<Cached<T> | null> {
  try {
    const raw = await AsyncStorage.getItem(key);
    if (raw === null) return null;
    const parsed = JSON.parse(raw);
    if (typeof parsed?.savedAt !== "string" || isNaN(Date.parse(parsed.savedAt)) || !isValid(parsed.data)) return null;
    return parsed as Cached<T>;
  } catch {
    return null;   // unreadable storage behaves like no copy; the network response replaces it
  }
}

export async function saveCached<T>(key: string, data: T): Promise<void> {
  try {
    await AsyncStorage.setItem(key, JSON.stringify({ savedAt: new Date().toISOString(), data }));
  } catch (err) {
    console.warn("Could not save offline copy", key, err);   // the screen still has the fresh data
  }
}

/** "Dec 9, 4:30 PM" (en-PH, like History). */
export function formatSavedAt(iso: string): string {
  const date = new Date(iso);
  return `${date.toLocaleDateString("en-PH", { month: "short", day: "numeric" })}, ${date.toLocaleTimeString("en-PH", { hour: "numeric", minute: "2-digit" })}`;
}

/** Today's date as YYYY-MM-DD in the phone's time zone (forecast dates are local). */
export function localIsoDate(now = new Date()): string {
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}
