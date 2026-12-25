import { BUSINESS } from "../data/business";
import { itemCount, money, totals, type Totals } from "../store/rules";
import type { Mode } from "../store/types";
import { useOrderStore } from "../store/useOrderStore";

/** How far the subtotal is from free delivery, in words. */
export function deliveryHint(subtotal: number): string {
  const d = BUSINESS.delivery;
  if (subtotal >= d.freeFrom) return "Free delivery on this order.";
  if (subtotal < d.minimum) return `Delivery needs ${money(d.minimum)} or more; pickup has no minimum.`;
  return `Add ${money(d.freeFrom - subtotal)} for free delivery.`;
}

export function TotalsRows({ t, mode }: { t: Totals; mode: Mode }) {
  const rows: [string, string][] = [["Subtotal", money(t.subtotal)]];
  if (mode === "delivery") rows.push(["Delivery", t.delivery ? money(t.delivery) : "Free"]);
  rows.push(["GST (5%)", money(t.gst)], ["QST (9.975%)", money(t.qst)]);
  if (t.tip) rows.push(["Tip", money(t.tip)]);
  return (
    <>
      {rows.map(([label, value], i) => (
        <div key={label} className={i === 0 ? "row" : "row minor"}>
          <span>{label}</span>
          <span>{value}</span>
        </div>
      ))}
      <div className="row total">
        <span>Total</span>
        <span>{money(t.total)}</span>
      </div>
    </>
  );
}

/** The cart at a glance, beside the menu. */
export function MenuSummary() {
  const cart = useOrderStore((s) => s.cart);
  const count = itemCount(cart);
  const t = totals(cart, "pickup");
  return (
    <aside className="summary sticky" aria-labelledby="summary-title">
      <h2 id="summary-title">Your order</h2>
      {count === 0 ? (
        <p className="muted">Nothing yet. Press Add to order on any dish.</p>
      ) : (
        <>
          {cart.map((i) => (
            <div className="row" key={i.id}>
              <span>
                {i.qty} × {i.name}
              </span>
              <span>{money(i.price * i.qty)}</span>
            </div>
          ))}
          <div className="row total">
            <span>Subtotal</span>
            <span>{money(t.subtotal)}</span>
          </div>
          <p className="hint">{deliveryHint(t.subtotal)} Taxes are added at checkout.</p>
          <a className="btn accent block" href="/order">
            Checkout
          </a>
        </>
      )}
    </aside>
  );
}
