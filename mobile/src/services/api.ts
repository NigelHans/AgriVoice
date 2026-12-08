/**
 * API Service — centralised HTTP calls to the FastAPI backend.
 * All endpoints are routed through this file.
 */
import axios from "axios";
import type { ChatResponse, CropPrice, VoiceResponse, WeatherForecast } from "../types";
import * as mocks from "./mocks";

// In production, replace with your deployed backend URL.
const BASE_URL = process.env.EXPO_PUBLIC_BACKEND_URL ?? "http://localhost:8000";

// A free hosted backend (Render) sleeps when idle and needs up to ~1 min to wake, so the first request
// after a quiet spell is slow. shortcut: one long timeout for all calls; lower it on a paid always-on plan.
// Sent with every backend request; the hosted backend requires it for voice and chat (APP_API_KEY on Render)
const APP_KEY = process.env.EXPO_PUBLIC_APP_KEY;
const api = axios.create({
  baseURL: BASE_URL,
  timeout: 75_000,
  headers: APP_KEY ? { "X-App-Key": APP_KEY } : undefined,
});

// EXPO_PUBLIC_USE_MOCKS=true returns sample data from ./mocks instead of calling the backend.
// shortcut: for UI work only; leave it unset (off) for real testing and release builds.
const USE_MOCKS = process.env.EXPO_PUBLIC_USE_MOCKS === "true";

// Render's free plan sleeps after 15 minutes without requests; a ping at most this often keeps the cost tiny
const WAKE_INTERVAL_MS = 10 * 60_000;
let lastWake = -Infinity;

/**
 * Fire-and-forget ping at app start and whenever the app returns to the foreground, so a sleeping
 * backend is awake by the time the farmer asks. Skipped if the last ping was under 10 minutes ago.
 */
export function wakeBackend(now = Date.now()): void {
  if (USE_MOCKS || now - lastWake < WAKE_INTERVAL_MS) return;
  lastWake = now;
  api.get("/health").catch(() => {});   // failures surface on the real request instead
}

// ---------------------------------------------------------------------------
// Voice
// ---------------------------------------------------------------------------
export async function sendVoiceQuery(
  audioUri: string,
  language: string,
  location: string = ""
): Promise<VoiceResponse> {
  if (USE_MOCKS) return mocks.sendVoiceQuery(language, location);
  const formData = new FormData();
  formData.append("audio", {
    uri: audioUri,
    name: "recording.m4a",
    type: "audio/mp4",
  } as any);
  formData.append("language", language);
  formData.append("location", location);

  const response = await api.post("/api/v1/voice/transcribe", formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
  return response.data;
}

// ---------------------------------------------------------------------------
// Chat (text fallback)
// ---------------------------------------------------------------------------
export async function sendTextQuery(
  message: string,
  language: string,
  location: string = "",
  history: any[] = []
): Promise<ChatResponse> {
  if (USE_MOCKS) return mocks.sendTextQuery(message, language, location);
  const response = await api.post("/api/v1/chat/ask", { message, language, location, history });
  return response.data;
}

/** Translates an answer already on screen into the newly selected language. */
export async function translateText(text: string, language: string): Promise<string> {
  if (USE_MOCKS) return mocks.translateText(text, language);
  const response = await api.post("/api/v1/chat/translate", { text, language });
  return response.data.text;
}

// ---------------------------------------------------------------------------
// Errors
// ---------------------------------------------------------------------------
export type ApiErrorKind = "offline" | "timeout" | "unclear" | "serviceDown" | "busy" | "server" | "unknown";

/**
 * What kind of failure a request had, for translated UI messages (see i18n API_ERROR_KEYS).
 * Backend `detail` text is English and is not shown; log the error itself separately.
 */
export function classifyApiError(err: unknown): { kind: ApiErrorKind; status?: number } {
  if (!axios.isAxiosError(err)) return { kind: "unknown" };
  if (!err.response) {
    return { kind: err.code === "ECONNABORTED" || err.code === "ETIMEDOUT" ? "timeout" : "offline" };
  }
  const { status } = err.response;
  if (status === 400 || status === 422) return { kind: "unclear", status };
  if (status === 502) return { kind: "serviceDown", status };
  if (status === 429) return { kind: "busy", status };   // backend request limit (core/security.py)
  return { kind: "server", status };
}

// ---------------------------------------------------------------------------
// Market Prices
// ---------------------------------------------------------------------------
export async function fetchMarketPrices(region = "", crop = ""): Promise<CropPrice[]> {
  if (USE_MOCKS) return mocks.fetchMarketPrices();
  const response = await api.get("/api/v1/market/prices", { params: { region, crop } });
  return response.data.prices;
}

export async function fetchPriceHistory(cropName: string, days = 30, region?: string) {
  if (USE_MOCKS) return mocks.fetchPriceHistory(cropName, days, region);
  // Crop names can contain spaces, commas and brackets, e.g. "Rice (regular, milled)"
  const response = await api.get(`/api/v1/market/history/${encodeURIComponent(cropName)}`, { params: { days, region } });
  return response.data;
}

// ---------------------------------------------------------------------------
// Weather
// ---------------------------------------------------------------------------
// The phone asks Open-Meteo directly: the hosted backend shares its outbound IP with other apps and
// Open-Meteo's free tier rate-limits it (429). Same request as backend/app/services/weather_service.py.
const OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast";

async function fetchOpenMeteo(lat: number, lon: number): Promise<WeatherForecast> {
  const response = await axios.get(OPEN_METEO_URL, {
    timeout: 15_000,
    params: {
      latitude: lat,
      longitude: lon,
      daily: "temperature_2m_max,temperature_2m_min,precipitation_probability_max,windspeed_10m_max,weathercode",
      timezone: "Asia/Manila",
      forecast_days: 7,
    },
  });
  const d = response.data?.daily;
  if (!d || !Array.isArray(d.time)) throw new Error("Open-Meteo response has no daily forecast");
  return {
    latitude: lat,
    longitude: lon,
    daily: d.time.map((date: string, i: number) => ({
      date,
      temp_max: d.temperature_2m_max?.[i] ?? null,
      temp_min: d.temperature_2m_min?.[i] ?? null,
      rain_probability: d.precipitation_probability_max?.[i] ?? null,
      wind_speed: d.windspeed_10m_max?.[i] ?? null,
      weather_code: d.weathercode?.[i] ?? null,
    })),
  };
}

export async function fetchWeather(lat: number, lon: number): Promise<WeatherForecast> {
  if (USE_MOCKS) return mocks.fetchWeather(lat, lon);
  try {
    return await fetchOpenMeteo(lat, lon);
  } catch (err) {
    // Open-Meteo unreachable from this phone: the backend route is the fallback
    console.warn("Direct Open-Meteo request failed; trying the backend", err);
    const response = await api.get("/api/v1/weather/forecast", { params: { lat, lon } });
    return response.data;
  }
}
