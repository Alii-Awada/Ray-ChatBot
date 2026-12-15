import { useEffect, type ReactNode } from "react";
import { BUSINESS } from "../data/business";
import { itemCount } from "../store/rules";
import { useDispatch, useOrderStore } from "../store/useOrderStore";

const NAV: [string, string][] = [
  ["/", "Home"],
  ["/menu", "Menu"],
  ["/ordering", "Pickup & delivery"],
  ["/hours-location", "Hours & location"],
  ["/allergens", "Allergens"],
  ["/catering", "Events & catering"],
  ["/faq", "FAQ"],
  ["/contact", "Contact"],
];

function Header({ path }: { path: string }) {
  const count = useOrderStore((s) => itemCount(s.cart));
  return (
    <header className="site-header">
      <a className="brand" href="/">
        Fern <span>&amp;</span> Fire
      </a>
      <nav aria-label="Main">
        {NAV.map(([href, label]) => (
          <a key={href} href={href} aria-current={href === path ? "page" : undefined}>
            {label}
          </a>
        ))}
        <a className="cart-link" href="/order">
          Your order<span data-cart-count="">{count}</span>
        </a>
      </nav>
    </header>
  );
}

function Footer() {
  return (
    <footer className="site-footer">
      <div className="inner">
        <div>
          <strong>{BUSINESS.name}</strong> · {BUSINESS.address} · {BUSINESS.phone} · {BUSINESS.email}
        </div>
        <div>
          Tue–Thu 11:30–21:30 · Fri–Sat 11:30–23:00 · Sun 12:00–21:00 · closed Monday ·{" "}
          <a href="/track">Track an order</a>
        </div>
        <div>
          Fern &amp; Fire is a fictional pizzeria made to test the chatbot. Orders placed here are not
          real and nothing is charged.
        </div>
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
      <Header path={path} />
      <main>{children}</main>
      <Footer />
      <Toast />
    </>
  );
}
