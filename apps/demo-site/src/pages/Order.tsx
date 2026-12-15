import { useMemo, useState, type FormEvent } from "react";
import { useNow } from "../components/useNow";
import { BUSINESS } from "../data/business";
import {
  canOrderNow,
  describe,
  money,
  newOrderNumber,
  slotOptions,
  totals,
  validate,
  type CheckoutForm,
  type Totals,
} from "../store/rules";
import type { Mode, Order } from "../store/types";
import { useDispatch, useOrderStore } from "../store/useOrderStore";

function TotalsTable({ t, mode }: { t: Totals; mode: Mode }) {
  const rows: [string, string][] = [["Subtotal", money(t.subtotal)]];
  if (mode === "delivery") rows.push(["Delivery", t.delivery ? money(t.delivery) : "Free"]);
  rows.push(["GST (5%)", money(t.gst)], ["QST (9.975%)", money(t.qst)]);
  if (t.tip) rows.push(["Tip", money(t.tip)]);
  return (
    <div className="totals">
      {rows.map(([label, value]) => (
        <div key={label}>
          <span>{label}</span>
          <span>{value}</span>
        </div>
      ))}
      <div className="grand">
        <span>Total</span>
        <span>{money(t.total)}</span>
      </div>
    </div>
  );
}

function CartItems() {
  const cart = useOrderStore((s) => s.cart);
  const dispatch = useDispatch();
  return (
    <div>
      {cart.map((i) => (
        <div className="cart-row" key={i.id}>
          <span>
            {i.name}
            <br />
            <small>{money(i.price)} each</small>
          </span>
          <span className="qty">
            <button type="button" aria-label={`One less ${i.name}`} onClick={() => dispatch({ type: "cart/setQty", id: i.id, qty: i.qty - 1 })}>
              −
            </button>
            <span>{i.qty}</span>
            <button type="button" aria-label={`One more ${i.name}`} onClick={() => dispatch({ type: "cart/setQty", id: i.id, qty: i.qty + 1 })}>
              +
            </button>
          </span>
          <strong>{money(i.price * i.qty)}</strong>
        </div>
      ))}
    </div>
  );
}

const EMPTY_FORM: CheckoutForm = { mode: "pickup", name: "", phone: "", address: "", postal: "", when: "" };

function Checkout({ onPlaced }: { onPlaced: (order: Order) => void }) {
  const cart = useOrderStore((s) => s.cart);
  const dispatch = useDispatch();
  const now = useNow(60_000);
  const [form, setForm] = useState<CheckoutForm>(EMPTY_FORM);
  const [tipRate, setTipRate] = useState<number>(BUSINESS.defaultTipRate);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");

  const asap = now !== null && canOrderNow(now);
  const groups = useMemo(() => (now ? slotOptions(now) : []), [now]);
  const firstSlot = asap ? "asap" : (groups[0]?.slots[0]?.value ?? "");
  const when = form.when || firstSlot;
  const t = totals(cart, form.mode, tipRate);

  const field = (key: keyof CheckoutForm) => ({
    value: form[key],
    onChange: (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value }),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const filled = { ...form, when };
    const problem = validate(cart, filled);
    setError(problem ?? "");
    if (problem) return;
    const order: Order = {
      number: newOrderNumber(),
      createdAt: new Date().toISOString(),
      mode: filled.mode,
      when,
      name: filled.name.trim(),
      phone: filled.phone.trim(),
      address: filled.mode === "delivery" ? `${filled.address.trim()}, ${filled.postal.trim().toUpperCase()}` : "",
      notes: notes.trim(),
      items: cart,
      totals: t,
      cancelled: false,
    };
    dispatch({ type: "order/place", order });
    onPlaced(order);
  }

  return (
    <div className="order-layout">
      <section className="panel" aria-labelledby="cart-title">
        <h2 id="cart-title">Items</h2>
        <CartItems />
        {cart.length === 0 ? (
          <p>
            Your order is empty. <a href="/menu">Browse the menu</a> and press Add to order.
          </p>
        ) : (
          <TotalsTable t={t} mode={form.mode} />
        )}
      </section>
      {cart.length > 0 && (
        <section className="panel" aria-labelledby="checkout-title">
          <h2 id="checkout-title">Checkout</h2>
          <form className="checkout" noValidate onSubmit={submit}>
            <div className="choice" role="radiogroup" aria-label="Pickup or delivery">
              {(["pickup", "delivery"] as const).map((m) => (
                <label key={m}>
                  <input type="radio" name="mode" value={m} checked={form.mode === m} onChange={() => setForm({ ...form, mode: m })} />{" "}
                  {m === "pickup" ? "Pickup" : "Delivery"}
                </label>
              ))}
            </div>
            <label>
              Name <input name="name" autoComplete="name" required {...field("name")} />
            </label>
            <label>
              Phone <input name="phone" type="tel" autoComplete="tel" required placeholder="418-555-0100" {...field("phone")} />
            </label>
            {form.mode === "delivery" && (
              <div className="fields">
                <label>
                  Street address <input name="address" autoComplete="street-address" {...field("address")} />
                </label>
                <label>
                  Postal code <input name="postal" autoComplete="postal-code" placeholder="G1K 3B2" {...field("postal")} />
                </label>
              </div>
            )}
            <label>
              When
              <select name="when" value={when} onChange={(e) => setForm({ ...form, when: e.target.value })}>
                {asap && <option value="asap">As soon as possible</option>}
                {groups.map((g) => (
                  <optgroup key={g.label} label={g.label}>
                    {g.slots.map((s) => (
                      <option key={s.value} value={s.value}>
                        {g.label} {s.label}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </label>
            <label>
              Tip
              <select name="tip" value={tipRate} onChange={(e) => setTipRate(Number(e.target.value))}>
                {BUSINESS.tipRates.map((r) => (
                  <option key={r} value={r}>
                    {r === 0 ? "No tip" : `${Math.round(r * 100)}%`}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Notes for the kitchen (allergies, well done, cut in squares)
              <textarea name="notes" rows={3} maxLength={300} value={notes} onChange={(e) => setNotes(e.target.value)} />
            </label>
            <p className="error" role="alert">
              {error}
            </p>
            <button className="btn" type="submit">
              Place order
            </button>
            <p>
              <small>You pay at pickup or on delivery. This is a test pizzeria: no order is real.</small>
            </p>
          </form>
        </section>
      )}
    </div>
  );
}

function Confirmation({ order }: { order: Order }) {
  const paid = order.mode === "pickup" ? ", paid at pickup." : ", paid by card at the door.";
  return (
    <section className="panel">
      <h2>Thank you, your order is placed</h2>
      <p className="success">
        Order number <strong>{order.number}</strong>
      </p>
      <p>
        {describe(order)} Total {money(order.totals.total)}
        {paid}
      </p>
      <p>
        <a className="btn" href={`/track?n=${encodeURIComponent(order.number)}`}>
          Track this order
        </a>{" "}
        <a className="btn secondary" href="/menu">
          Back to the menu
        </a>
      </p>
    </section>
  );
}

export function OrderPage() {
  const [placed, setPlaced] = useState<Order | null>(null);
  return (
    <>
      <h1>Your order</h1>
      {placed ? <Confirmation order={placed} /> : <Checkout onPlaced={setPlaced} />}
    </>
  );
}
