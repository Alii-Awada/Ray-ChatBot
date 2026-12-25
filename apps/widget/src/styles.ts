// Styles live inside the Shadow DOM so host-page CSS can't leak in (and ours can't leak out).
// The look comes from the tenant's manifest branding (see `themeVars`): every colour, the
// heading font and the corner radius are CSS variables set on `.root`.
import type { Branding } from "./api";

const SANS = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif';
const SERIF = '"Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif';
const HEX = /^#[0-9a-fA-F]{6}$/;

export const DEFAULT_THEME = {
  "--primary": "#0B5FFF",
  "--accent": "#0B5FFF",
  "--header": "#0B5FFF",
  "--surface": "#FFFFFF",
  "--radius": "12px",
  "--heading-font": SANS,
} as const;

export type ThemeVars = Record<keyof typeof DEFAULT_THEME, string>;

const hex = (v: unknown): string | null => (typeof v === "string" && HEX.test(v) ? v : null);

/** CSS variables for a tenant's branding. Values are re-checked here: anything unexpected
 * falls back to the default, so a bad value can never become arbitrary CSS. */
export function themeVars(b: Partial<Branding> | null | undefined): ThemeVars {
  if (!b) return { ...DEFAULT_THEME };
  const primary = hex(b.primary_color) ?? DEFAULT_THEME["--primary"];
  const radius = typeof b.corner_radius === "number" && b.corner_radius >= 0 && b.corner_radius <= 24
    ? Math.round(b.corner_radius) : 12;
  return {
    "--primary": primary,
    "--accent": hex(b.accent_color) ?? primary,
    "--header": hex(b.header_color) ?? primary,
    "--surface": hex(b.surface_color) ?? DEFAULT_THEME["--surface"],
    "--radius": `${radius}px`,
    "--heading-font": b.heading_font === "serif" ? SERIF : SANS,
  };
}

/** Dark-mode surface, replacing the branding's (light) surface colour while the host page is
 * dark; the rest of the dark palette is in `.root.dark` below. */
export const DARK_VARS = { "--surface": "#191E1B" } as const;

/** The host page is in dark mode: `<html data-theme="dark">` or `<html class="dark">`. */
export function hostIsDark(doc: Document): boolean {
  const html = doc.documentElement;
  return html.dataset.theme === "dark" || html.classList.contains("dark");
}

type Store = Pick<Storage, "getItem" | "setItem">;
const themeKey = (widgetKey: string) => `chatbot-theme:${widgetKey}`;

function siteStorage(): Store | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

/** The branding seen on an earlier visit, so the launcher has the site's colours before
 * the first session. Only display fields are kept; nothing about the visitor. */
export function loadTheme(widgetKey: string, store: Store | null = siteStorage()): Partial<Branding> | null {
  try {
    const raw = store?.getItem(themeKey(widgetKey));
    const data = raw ? (JSON.parse(raw) as Partial<Branding>) : null;
    return data && typeof data === "object" ? data : null;
  } catch {
    return null;
  }
}

export function saveTheme(widgetKey: string, b: Branding, store: Store | null = siteStorage()): void {
  const { bot_name, primary_color, accent_color, header_color, surface_color, heading_font, corner_radius, position } = b;
  try {
    store?.setItem(
      themeKey(widgetKey),
      JSON.stringify({ bot_name, primary_color, accent_color, header_color, surface_color, heading_font, corner_radius, position }),
    );
  } catch {
    /* storage blocked: the launcher just uses the default colours until the chat opens */
  }
}

export const styles = `
:host { all: initial; }
* { box-sizing: border-box; font-family: ${SANS}; }
.root { position: fixed; bottom: 20px; z-index: 2147483000; color: var(--ink);
  --ink: #1f2421; --muted: #5e665f; --link: var(--primary); --field: #fff;
  --line: color-mix(in srgb, var(--ink) 14%, var(--surface));
  --tint: color-mix(in srgb, var(--primary) 7%, var(--surface));
  --shadow: 0 12px 40px rgba(20, 24, 21, .28); }
.root.dark { --ink: #ECE7DC; --muted: #A6ADA5; --field: #111412;
  --link: color-mix(in srgb, var(--primary) 40%, #fff); --shadow: 0 12px 40px rgba(0, 0, 0, .55); }
.root.right { right: 20px; } .root.left { left: 20px; }
.launcher { width: 58px; height: 58px; border-radius: 50%; border: 3px solid var(--surface);
  cursor: pointer; background: var(--accent); color: #fff; display: grid; place-items: center;
  box-shadow: 0 6px 18px rgba(20, 24, 21, .3); transition: transform .15s ease; }
.launcher:hover { transform: translateY(-2px); }
.launcher svg { width: 26px; height: 26px; }
.launcher:focus-visible, button:focus-visible, a:focus-visible {
  outline: 3px solid var(--accent); outline-offset: 2px; }
.panel { position: absolute; bottom: 74px; width: min(390px, calc(100vw - 32px));
  height: min(580px, calc(100vh - 120px)); background: var(--surface); color: var(--ink);
  border: 1px solid var(--line); border-radius: var(--radius); box-shadow: var(--shadow);
  display: flex; flex-direction: column; overflow: hidden; }
.root.right .panel { right: 0; } .root.left .panel { left: 0; }
.header { background: var(--header); color: #fff; padding: 12px 14px;
  border-bottom: 3px solid var(--accent); display: flex; justify-content: space-between;
  align-items: center; gap: 10px; }
.header .title { font-family: var(--heading-font); font-weight: 700; font-size: 17px;
  letter-spacing: .01em; }
.header .sub { display: block; font-size: 11px; font-weight: 400; opacity: .75; letter-spacing: 0; }
.header button { background: transparent; border: none; color: #fff; font-size: 22px; line-height: 1;
  cursor: pointer; padding: 2px 6px; border-radius: 4px; }
.header button:hover { background: rgba(255, 255, 255, .12); }
.log { flex: 1; overflow-y: auto; padding: 14px 12px; display: flex; flex-direction: column; gap: 10px; }
.msg { max-width: 86%; padding: 9px 12px; border-radius: var(--radius); line-height: 1.5; font-size: 14px;
  white-space: pre-wrap; word-wrap: break-word; }
.msg.user { align-self: flex-end; background: var(--primary); color: #fff; border-bottom-right-radius: 2px; }
.msg.bot { align-self: flex-start; background: var(--tint); color: var(--ink);
  border: 1px solid var(--line); border-bottom-left-radius: 2px; }
.msg a { color: inherit; text-decoration: underline; text-underline-offset: 2px; }
.msg.bot a { color: var(--link); }
.cite { font-size: 11px; vertical-align: super; margin-left: 1px; text-decoration: none !important; }
.sources { margin: 8px 0 0; padding: 6px 0 0 18px; font-size: 12px; border-top: 1px dashed var(--line); }
.order { margin-top: 8px; background: var(--surface); border: 1px solid var(--line);
  border-left: 3px solid var(--accent); border-radius: var(--radius); padding: 8px 10px; white-space: normal; }
.order ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.order li { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.order .item { flex: 1; min-width: 0; font-weight: 600; }
.order .price { font-variant-numeric: tabular-nums; color: var(--link); font-weight: 700; }
.order button { background: var(--accent); color: #fff; border: none; border-radius: var(--radius);
  padding: 5px 10px; cursor: pointer; font-size: 12px; font-weight: 600; }
.order button:hover { filter: brightness(.92); }
.order .note { flex-basis: 100%; font-size: 12px; color: #b3261e; }
.msg .order .checkout { display: block; margin-top: 10px; text-align: center; background: var(--primary);
  color: #fff; border-radius: var(--radius); padding: 8px; font-weight: 700; text-decoration: none; }
.msg .order .checkout.quiet { background: var(--surface); color: var(--link); border: 1px solid var(--link); }
.status { font-size: 12px; color: var(--muted); font-style: italic; }
.fb { margin-top: 6px; display: flex; gap: 6px; }
.fb button { background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
  cursor: pointer; font-size: 12px; padding: 2px 7px; }
.fb button[aria-pressed="true"] { background: var(--tint); border-color: var(--primary); }
form { display: flex; gap: 8px; padding: 10px; border-top: 1px solid var(--line);
  background: color-mix(in srgb, var(--ink) 3%, var(--surface)); }
textarea { flex: 1; resize: none; border: 1px solid var(--line); border-radius: var(--radius);
  padding: 9px 10px; font-size: 14px; height: 42px; color: var(--ink); background: var(--field); }
textarea:focus { outline: 2px solid var(--primary); outline-offset: -1px; border-color: var(--primary); }
form button { background: var(--primary); color: #fff; border: none; border-radius: var(--radius);
  padding: 0 16px; cursor: pointer; font-weight: 700; }
form button:disabled { opacity: .45; cursor: default; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
@media (prefers-reduced-motion: no-preference) { .panel { animation: pop .15s ease-out; } }
@media (prefers-reduced-motion: reduce) { .launcher { transition: none; } }
@keyframes pop { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
`;
