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

export function askQuestion(question) {
  return request("/ask", { method: "POST", body: JSON.stringify({ question }) });
}

// A React "hook": fetches `path` when the component appears, and again every `refreshMs`
// milliseconds if given. Returns { data, error, loading, reload }.
export function useApi(path, refreshMs = null) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const reload = useCallback(async () => {
    try {
      setData(await request(path));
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
