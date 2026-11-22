"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

type Theme = "light" | "dark";
const Context = createContext<{ theme: Theme; setTheme: (theme: Theme) => void }>({
  theme: "light", setTheme: () => undefined,
});

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setCurrent] = useState<Theme>("light");
  useEffect(() => {
    const preference = localStorage.getItem("markethub-theme");
    const chosen = preference === "light" || preference === "dark"
      ? preference : matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    setCurrent(chosen);
    document.documentElement.dataset.theme = chosen;
  }, []);

  function setTheme(chosen: Theme) {
    document.documentElement.dataset.theme = chosen;
    localStorage.setItem("markethub-theme", chosen);
    setCurrent(chosen);
  }
  return <Context.Provider value={{ theme, setTheme }}>{children}</Context.Provider>;
}

export const useTheme = () => useContext(Context);

export function ThemeToggle() {
  const { theme, setTheme } = useTheme();
  return <div className="segmented theme-switch" role="group" aria-label="Color theme">
    <button type="button" aria-pressed={theme === "light"} onClick={() => setTheme("light")}>Light</button>
    <button type="button" aria-pressed={theme === "dark"} onClick={() => setTheme("dark")}>Dark</button>
  </div>;
}
