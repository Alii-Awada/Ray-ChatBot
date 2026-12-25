import { describe, expect, it } from "vitest";
import type { Branding } from "./api";
import { DEFAULT_THEME, hostIsDark, loadTheme, saveTheme, themeVars } from "./styles";

const fern: Branding = {
  bot_name: "Fern & Fire Assistant",
  primary_color: "#2F5D3A",
  accent_color: "#D9532B",
  header_color: "#1C201D",
  surface_color: "#FFFDF8",
  heading_font: "serif",
  corner_radius: 6,
  position: "bottom-right",
  greeting: "Hi!",
};

function memoryStore() {
  const data = new Map<string, string>();
  return {
    data,
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => void data.set(k, v),
  };
}

describe("themeVars", () => {
  it("maps the tenant's branding to CSS variables", () => {
    const vars = themeVars(fern);
    expect(vars["--primary"]).toBe("#2F5D3A");
    expect(vars["--accent"]).toBe("#D9532B");
    expect(vars["--header"]).toBe("#1C201D");
    expect(vars["--surface"]).toBe("#FFFDF8");
    expect(vars["--radius"]).toBe("6px");
    expect(vars["--heading-font"]).toContain("serif");
  });

  it("derives missing colours from the primary one, and defaults without branding", () => {
    const vars = themeVars({ primary_color: "#123456" });
    expect(vars["--accent"]).toBe("#123456");
    expect(vars["--header"]).toBe("#123456");
    expect(vars["--surface"]).toBe("#FFFFFF");
    expect(vars["--radius"]).toBe("12px");
    expect(themeVars(null)).toEqual(DEFAULT_THEME);
  });

  it("never passes an unexpected value through as CSS", () => {
    const vars = themeVars({
      primary_color: "red; background: url(https://x.example)",
      accent_color: "#12345",
      corner_radius: 400,
      heading_font: "Comic Sans" as never,
    });
    expect(vars["--primary"]).toBe(DEFAULT_THEME["--primary"]);
    expect(vars["--accent"]).toBe(DEFAULT_THEME["--primary"]);
    expect(vars["--radius"]).toBe("12px");
    expect(vars["--heading-font"]).toBe(DEFAULT_THEME["--heading-font"]);
  });
});

describe("theme cache", () => {
  it("keeps only display fields and reads them back", () => {
    const store = memoryStore();
    saveTheme("pk_x", fern, store);
    const saved = JSON.parse(store.data.get("chatbot-theme:pk_x") ?? "{}");
    expect(saved).not.toHaveProperty("greeting");
    expect(loadTheme("pk_x", store)).toMatchObject({ primary_color: "#2F5D3A", heading_font: "serif" });
  });

  it("returns null for nothing stored, broken JSON or blocked storage", () => {
    const store = memoryStore();
    expect(loadTheme("pk_x", store)).toBeNull();
    store.data.set("chatbot-theme:pk_x", "{not json");
    expect(loadTheme("pk_x", store)).toBeNull();
    const blocked = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); } };
    expect(loadTheme("pk_x", blocked)).toBeNull();
    expect(() => saveTheme("pk_x", fern, blocked)).not.toThrow();
  });
});

describe("hostIsDark", () => {
  const page = (theme?: string, classes: string[] = []) =>
    ({ documentElement: { dataset: theme ? { theme } : {}, classList: { contains: (c: string) => classes.includes(c) } } }) as unknown as Document;

  it("follows the host page's data-theme or dark class", () => {
    expect(hostIsDark(page())).toBe(false);
    expect(hostIsDark(page("light"))).toBe(false);
    expect(hostIsDark(page("dark"))).toBe(true);
    expect(hostIsDark(page(undefined, ["dark"]))).toBe(true);
  });
});
