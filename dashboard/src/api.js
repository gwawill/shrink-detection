// Talking to the FastAPI backend (T17). The address can be changed with VITE_API_URL in a
// dashboard/.env file; by default it is the API running on this PC.
import { useCallback, useEffect, useState } from "react";

export const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";

async function request(path, options = {}) {
  const response = await fetch(`${API_URL}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(`${response.status} ${response.statusText}: ${detail.slice(0, 200)}`);
  }
  return response.json();
}

export const getJson = (path) => request(path);

// POST that never throws: returns { ok, body } or { ok: false, error } with the API's own
// explanation, such as "5 investigations have already started in the last hour".
export async function postJson(path, payload) {
  try {
    const response = await fetch(`${API_URL}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const body = await response.json().catch(() => null);
    if (response.ok) return { ok: true, body };
    const detail = typeof body?.detail === "string" ? body.detail : response.statusText;
    return { ok: false, error: detail };
  } catch (err) {
    return { ok: false, error: `Could not reach the API (${err.message}).` };
  }
}

export function askQuestion(question) {
  return request("/ask", { method: "POST", body: JSON.stringify({ question }) });
}

// F3: answers are remembered, so a page shows what it last saw at once and refreshes it in the
// background ("stale while revalidate"). They are kept in memory and in sessionStorage (the
// browser's storage for this tab, emptied when the tab closes), so even a page reload paints
// straight away. Panels that ask for the same address at the same moment share one request.
const STORE_PREFIX = "api:v1:";
const remembered = new Map();
const inFlight = new Map();

function cached(path) {
  if (remembered.has(path)) return remembered.get(path);
  try {
    const stored = sessionStorage.getItem(STORE_PREFIX + path);
    if (stored) {
      const value = JSON.parse(stored);
      remembered.set(path, value);
      return value;
    }
  } catch {
    // Storage blocked or broken: just fetch.
  }
  return undefined;
}

function remember(path, value) {
  remembered.set(path, value);
  try {
    sessionStorage.setItem(STORE_PREFIX + path, JSON.stringify(value));
  } catch {
    // Full or blocked: the memory copy still works for this visit.
  }
}

// One request per address at a time; everyone waiting gets the same answer.
function fetchShared(path) {
  if (!inFlight.has(path)) {
    const promise = request(path)
      .then((value) => {
        remember(path, value);
        return value;
      })
      .finally(() => inFlight.delete(path));
    inFlight.set(path, promise);
  }
  return inFlight.get(path);
}

// A React "hook": fetches `path` when the component appears, and again every `refreshMs`
// milliseconds if given. Returns { data, error, loading, reload }. Since F3 it starts with the
// remembered answer, if there is one, so `loading` is only true the very first time.
export function useApi(path, refreshMs = null) {
  const [data, setData] = useState(() => cached(path) ?? null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(() => cached(path) === undefined);

  const reload = useCallback(async () => {
    const known = cached(path);
    if (known !== undefined) {
      setData(known);
      setLoading(false);
    }
    try {
      setData(await fetchShared(path));
      setError(null);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [path]);

  useEffect(() => {
    reload();
    if (!refreshMs) return undefined;
    const timer = setInterval(reload, refreshMs);
    return () => clearInterval(timer); // stop the timer when the component goes away
  }, [reload, refreshMs]);

  return { data, error, loading, reload };
}
