import { useEffect, useState, type ReactNode } from "react";
import { BUSINESS } from "../data/business";
import { itemCount, orderWindow } from "../store/rules";
import { useDispatch, useOrderStore } from "../store/useOrderStore";
import { useNow } from "./useNow";

const NAV: [string, string][] = [
  ["/menu", "Menu"],
  ["/info", "Visit & info"],
  ["/order#track", "Track an order"],
];

const THEME_KEY = "ff-theme";

function clock(minutes: number): string {
  return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, "0")}`;
}

/** "Ordering open until 21:00" or when it opens; nothing in the prerendered HTML. */
function OrderingStatus() {
  const now = useNow(60_000);
  if (!now) return null;
  const w = orderWindow(now);
  const m = now.getHours() * 60 + now.getMinutes();
  const open = w !== null && m >= w.open && m < w.close;
  let text = "Ordering closed today · schedule ahead";
  if (open) text = `Ordering open until ${clock(w.close)}`;
  else if (w && m < w.open) text = `Ordering opens at ${clock(w.open)}`;
  return <span className={open ? "status" : "status closed"}>{text}</span>;
}

/** Light/dark switch. index.html sets data-theme before the first paint; the icons swap in CSS,
 * so the prerendered button is right in both modes. The choice is kept in localStorage. */
function ThemeToggle() {
  const [dark, setDark] = useState<boolean | null>(null);
  useEffect(() => setDark(document.documentElement.dataset.theme === "dark"), []);
  function toggle() {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem(THEME_KEY, next);
    } catch {
      /* storage blocked: the choice lasts for this page only */
    }
    setDark(next === "dark");
  }
  return (
    <button
      className="theme-toggle"
      type="button"
      onClick={toggle}
      aria-label="Dark mode"
      aria-pressed={dark ?? undefined}
      title="Switch light / dark mode"
    >
      <svg className="moon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
      </svg>
      <svg className="sun" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        <circle cx="12" cy="12" r="4" />
        <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
      </svg>
    </button>
  );
}

function Header({ path }: { path: string }) {
  const count = useOrderStore((s) => itemCount(s.cart));
  return (
    <header className="site-header">
      <div className="bar">
        <a className="brand" href="/">
          Fern <span>&amp;</span> Fire
        </a>
        <nav className="main-nav" aria-label="Main">
          {NAV.map(([href, label]) => (
            <a key={href} href={href} aria-current={href === path ? "page" : undefined}>
              {label}
            </a>
          ))}
        </nav>
        <OrderingStatus />
        <ThemeToggle />
        <a className="cart-link" href="/order" aria-current={path === "/order" ? "page" : undefined}>
          Your order<span data-cart-count="">{count}</span>
        </a>
      </div>
    </header>
  );
}

function Footer() {
  return (
    <footer className="site-footer">
      <div className="inner">
        <div>
          <strong>{BUSINESS.name}</strong>
          <br />
          <span className="dim">{BUSINESS.address}</span>
          <br />
          {BUSINESS.phone} · <a href={`mailto:${BUSINESS.email}`}>{BUSINESS.email}</a>
        </div>
        <div>
          <strong>Dining room</strong>
          <br />
          <span className="dim">
            Tue–Thu 11:30–21:30 · Fri–Sat 11:30–23:00
            <br />
            Sun 12:00–21:00 · closed Monday
          </span>
        </div>
        <div>
          <strong>Explore</strong>
          <br />
          <a href="/menu">Menu</a> · <a href="/menu#allergens">Allergens</a> · <a href="/info#delivery">Delivery</a>
          <br />
          <a href="/info#catering">Catering</a> · <a href="/info#faq">FAQ</a> · <a href="/order#track">Track an order</a>
        </div>
        <p className="fine">
          Fern &amp; Fire is a fictional pizzeria made to test the chatbot. Orders placed here are not real and
          nothing is charged.
        </p>
      </div>
    </footer>
  );
}

function Toast() {
  const toast = useOrderStore((s) => s.toast);
  const dispatch = useDispatch();
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => dispatch({ type: "toast/hide", id: toast.id }), 1800);
    return () => clearTimeout(timer);
  }, [toast, dispatch]);
  return (
    <div className={toast ? "toast show" : "toast"} role="status" aria-live="polite">
      {toast?.text}
    </div>
  );
}

export function Layout({ path, children }: { path: string; children: ReactNode }) {
  return (
    <>
      <a className="sr-only" href="#main">
        Skip to content
      </a>
      <Header path={path} />
      <main id="main">{children}</main>
      <Footer />
      <Toast />
    </>
  );
}
