// Light or dark (E4). The choice is "system" (follow the computer), "light" or "dark". Until
// someone chooses, it is "dark", the midnight glass look (H1). The choice is kept in this
// browser's localStorage, a small store each website gets in the browser, so it
// survives a reload. The resolved theme goes on <html> as data-theme="light" or "dark", and
// styles.css swaps its colours on that. index.html sets it once before the page draws, so the
// page never flashes the wrong colours; this hook keeps it up to date afterwards.
import { useEffect, useState } from "react";

const KEY = "theme";
const CHOICES = ["system", "light", "dark"];
const darkQuery = () => window.matchMedia?.("(prefers-color-scheme: dark)");

// Storage can be switched off (private windows, blocked site data), so every use is guarded.
function readChoice() {
  try {
    const saved = window.localStorage.getItem(KEY);
    return CHOICES.includes(saved) ? saved : "dark";
  } catch {
    return "dark";
  }
}

function saveChoice(choice) {
  try {
    // "system" is saved too, or a reload would fall back to dark.
    window.localStorage.setItem(KEY, choice);
  } catch {
    // Not saved: the choice still holds until the page is reloaded.
  }
}

export function useTheme() {
  const [choice, setChoice] = useState(readChoice);

  useEffect(() => {
    const apply = () => {
      const dark = choice === "dark" || (choice === "system" && darkQuery()?.matches);
      document.documentElement.dataset.theme = dark ? "dark" : "light";
    };
    apply();
    saveChoice(choice);
    if (choice !== "system") return undefined;
    // Follow the computer if its setting changes while the page is open.
    const query = darkQuery();
    query?.addEventListener("change", apply);
    return () => query?.removeEventListener("change", apply);
  }, [choice]);

  return [choice, setChoice];
}
