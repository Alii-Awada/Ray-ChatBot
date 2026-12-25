import { useEffect, useMemo, useState, type FormEvent } from "react";
import { deliveryHint, TotalsRows } from "../components/OrderSummary";
import { useNow } from "../components/useNow";
import { BUSINESS } from "../data/business";
import {
  canOrderNow,
  describe,
  money,
  newOrderNumber,
  progress,
  slotOptions,
  totals,
  validate,
  type CheckoutForm,
} from "../store/rules";
import type { Mode, Order } from "../store/types";
import { useDispatch, useOrderStore } from "../store/useOrderStore";

type Step = "cart" | "details" | "track";
const STEPS: [Step, string][] = [
  ["cart", "1 · Cart"],
  ["details", "2 · Details"],
  ["track", "3 · Track"],
];

function ModeSwitch({ mode, setMode }: { mode: Mode; setMode: (m: Mode) => void }) {
  return (
    <div className="seg" role="group" aria-label="Pickup or delivery">
      {(["pickup", "delivery"] as const).map((m) => (
        <button key={m} type="button" aria-pressed={mode === m} onClick={() => setMode(m)}>
          {m === "pickup" ? "Pickup" : "Delivery"}
        </button>
      ))}
    </div>
  );
}

function CartStep({ mode, setMode, next }: { mode: Mode; setMode: (m: Mode) => void; next: () => void }) {
  const cart = useOrderStore((s) => s.cart);
  const dispatch = useDispatch();
  if (cart.length === 0) {
    return (
      <div className="card">
        <p>
          Your order is empty. <a href="/menu">Browse the menu</a> and press Add to order.
        </p>
        <a className="btn accent" href="/menu">
          See the menu
        </a>
      </div>
    );
  }
  const subtotal = totals(cart, mode).subtotal;
  return (
    <div className="card">
      <h2>Items</h2>
      {cart.map((i) => (
        <div className="cart-row" key={i.id}>
          <span className="what">
            {i.name}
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
      <div className="form block" style={{ marginTop: "1.5rem" }}>
        <ModeSwitch mode={mode} setMode={setMode} />
        <p className="note">
          {mode === "pickup"
            ? `${BUSINESS.pickupEta} Pickup is free and has no minimum.`
            : `${BUSINESS.delivery.eta} ${deliveryHint(subtotal)} We deliver to postal codes starting with ${BUSINESS.delivery.prefixes.join(", ")}.`}
        </p>
        <div className="actions">
          <button className="btn accent lg" type="button" onClick={next}>
            Continue to details
          </button>
          <a className="btn ghost lg" href="/menu">
            Add more
          </a>
        </div>
      </div>
    </div>
  );
}

const EMPTY_FORM: Omit<CheckoutForm, "mode"> = { name: "", phone: "", address: "", postal: "", when: "" };

function DetailsStep(props: {
  mode: Mode;
  setMode: (m: Mode) => void;
  tipRate: number;
  setTipRate: (r: number) => void;
  onPlaced: (order: Order) => void;
}) {
  const { mode, setMode, tipRate, setTipRate, onPlaced } = props;
  const cart = useOrderStore((s) => s.cart);
  const dispatch = useDispatch();
  const now = useNow(60_000);
  const [form, setForm] = useState(EMPTY_FORM);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState("");

  const asap = now !== null && canOrderNow(now);
  const groups = useMemo(() => (now ? slotOptions(now) : []), [now]);
  const firstSlot = asap ? "asap" : (groups[0]?.slots[0]?.value ?? "");
  const when = form.when || firstSlot;

  const field = (key: keyof typeof EMPTY_FORM) => ({
    value: form[key],
    onChange: (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value }),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const filled: CheckoutForm = { ...form, mode, when };
    const problem = validate(cart, filled);
    setError(problem ?? "");
    if (problem) return;
    const order: Order = {
      number: newOrderNumber(),
      createdAt: new Date().toISOString(),
      mode,
      when,
      name: filled.name.trim(),
      phone: filled.phone.trim(),
      address: mode === "delivery" ? `${filled.address.trim()}, ${filled.postal.trim().toUpperCase()}` : "",
      notes: notes.trim(),
      items: cart,
      totals: totals(cart, mode, tipRate),
      cancelled: false,
    };
    dispatch({ type: "order/place", order });
    onPlaced(order);
  }

  if (cart.length === 0) {
    return (
      <div className="card">
        <p>
          Your order is empty. <a href="/menu">Browse the menu</a> and press Add to order.
        </p>
      </div>
    );
  }

  return (
    <div className="card">
      <h2>Details</h2>
      <form className="form" noValidate onSubmit={submit}>
        <ModeSwitch mode={mode} setMode={setMode} />
        <div className="two">
          <label>
            Name <input name="name" autoComplete="name" required {...field("name")} />
          </label>
          <label>
            Phone <input name="phone" type="tel" autoComplete="tel" required placeholder="418-555-0100" {...field("phone")} />
          </label>
        </div>
        {mode === "delivery" && (
          <div className="two">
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
        <div className="field">
          <span id="tip-label">Tip</span>
          <div className="chips" role="group" aria-labelledby="tip-label">
            {BUSINESS.tipRates.map((r) => (
              <button key={r} className="chip" type="button" aria-pressed={tipRate === r} onClick={() => setTipRate(r)}>
                {r === 0 ? "No tip" : `${Math.round(r * 100)}%`}
              </button>
            ))}
          </div>
        </div>
        <label>
          Notes for the kitchen (allergies, well done, cut in squares)
          <textarea name="notes" rows={3} maxLength={300} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </label>
        <p className="error" role="alert">
          {error}
        </p>
        <button className="btn accent lg" type="submit">
          Place order
        </button>
        <small>You pay at pickup or on delivery. This is a test pizzeria: no order is real.</small>
      </form>
    </div>
  );
}

function OrderStatus({ order, now }: { order: Order; now: Date }) {
  const dispatch = useDispatch();
  const p = progress(order, now.getTime());
  const where = order.mode === "pickup" ? "Pickup" : `Delivery to ${order.address}`;
  return (
    <div className="card form">
      <p className="order-number">Order {order.number}</p>
      <p>
        {where} · {describe(order)} Total {money(order.totals.total)}.
      </p>
      <ol className="progress">
        {order.cancelled ? (
          <li className="current">Cancelled</li>
        ) : (
          p.steps.map(([label], i) => (
            <li key={label} className={i < p.reached ? "done" : i === p.reached ? "current" : ""}>
              {label}
            </li>
          ))
        )}
      </ol>
      <ul>
        {order.items.map((i) => (
          <li key={i.id}>
            {i.qty} × {i.name}
          </li>
        ))}
      </ul>
      {p.cancellable && (
        <div>
          <button className="btn ghost" type="button" onClick={() => dispatch({ type: "order/cancel", number: order.number })}>
            Cancel this order
          </button>
        </div>
      )}
      <p className="success">
        {order.cancelled
          ? "This order was cancelled. Nothing was charged."
          : !p.cancellable && p.reached < p.steps.length - 1
            ? `To change this order now, call ${BUSINESS.phone}.`
            : ""}
      </p>
    </div>
  );
}

function TrackStep({ query, setQuery }: { query: string; setQuery: (n: string) => void }) {
  const orders = useOrderStore((s) => s.orders);
  const now = useNow(30_000);
  const [input, setInput] = useState(query);
  useEffect(() => setInput(query), [query]);
  const order = query ? orders[query.trim().toUpperCase()] : undefined;
  const recent = Object.values(orders)
    .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
    .slice(0, 4);

  function submit(e: FormEvent) {
    e.preventDefault();
    setQuery(input);
  }

  return (
    <div className="form">
      {order && now && <OrderStatus order={order} now={now} />}
      <div className="card">
        <h2>Track an order</h2>
        <form className="form" onSubmit={submit}>
          <label>
            Order number
            <input name="number" placeholder="FF-12345" required value={input} onChange={(e) => setInput(e.target.value)} />
          </label>
          <button className="btn" type="submit">
            Find my order
          </button>
        </form>
        <p className="error" role="alert">
          {query && !order
            ? `No order ${query} in this browser. Check the number (it starts with ${BUSINESS.orderPrefix}).`
            : ""}
        </p>
        {recent.length > 0 && (
          <div className="chips" style={{ marginTop: "1rem" }} aria-label="Your recent orders">
            {recent.map((o) => (
              <button key={o.number} className="chip" type="button" aria-pressed={o.number === order?.number} onClick={() => setQuery(o.number)}>
                {o.number}
              </button>
            ))}
          </div>
        )}
        <p style={{ marginTop: "1rem" }}>
          <small>Orders are kept in this browser only (this is a test pizzeria).</small>
        </p>
      </div>
    </div>
  );
}

function Summary({ mode, tipRate }: { mode: Mode; tipRate: number }) {
  const cart = useOrderStore((s) => s.cart);
  if (cart.length === 0) return null;
  return (
    <aside className="summary sticky" aria-labelledby="summary-title">
      <h2 id="summary-title">Summary</h2>
      <TotalsRows t={totals(cart, mode, tipRate)} mode={mode} />
      <p className="hint">{mode === "delivery" ? deliveryHint(totals(cart, mode).subtotal) : "Pickup: no fee, no minimum."}</p>
    </aside>
  );
}

/** The step a URL asks for: ``?n=FF-12345`` or ``#track`` (old /track links redirect here). */
function stepFromUrl(): { step: Step; n: string } {
  const n = new URLSearchParams(location.search).get("n") ?? "";
  return { step: n || location.hash === "#track" ? "track" : "cart", n };
}

export function OrderPage() {
  const [step, setStep] = useState<Step>("cart");
  const [mode, setMode] = useState<Mode>("pickup");
  const [tipRate, setTipRate] = useState<number>(BUSINESS.defaultTipRate);
  const [query, setQuery] = useState("");

  useEffect(() => {
    const read = () => {
      const u = stepFromUrl();
      setStep(u.step);
      if (u.n) setQuery(u.n);
    };
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);

  function go(next: Step) {
    setStep(next);
    history.replaceState(null, "", next === "track" ? `${location.pathname}${location.search}#track` : location.pathname);
    window.scrollTo({ top: 0 });
  }

  function placed(order: Order) {
    setQuery(order.number);
    history.replaceState(null, "", `${location.pathname}?n=${encodeURIComponent(order.number)}#track`);
    setStep("track");
    window.scrollTo({ top: 0 });
  }

  return (
    <>
      <div className="page-head">
        <h1>{step === "track" ? "Track your order" : "Your order"}</h1>
      </div>
      <div className="seg steps" role="tablist" aria-label="Order steps">
        {STEPS.map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={step === id} aria-controls="order-panel" onClick={() => go(id)}>
            {label}
          </button>
        ))}
      </div>
      <div className="with-aside">
        <div className="content" id="order-panel" role="tabpanel">
          {step === "cart" && <CartStep mode={mode} setMode={setMode} next={() => go("details")} />}
          {step === "details" && (
            <DetailsStep mode={mode} setMode={setMode} tipRate={tipRate} setTipRate={setTipRate} onPlaced={placed} />
          )}
          {step === "track" && <TrackStep query={query} setQuery={setQuery} />}
        </div>
        {step !== "track" && <Summary mode={mode} tipRate={tipRate} />}
      </div>
    </>
  );
}
