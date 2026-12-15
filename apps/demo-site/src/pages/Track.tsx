import { useEffect, useState, type FormEvent } from "react";
import { useNow } from "../components/useNow";
import { BUSINESS } from "../data/business";
import { describe, money, progress } from "../store/rules";
import type { Order } from "../store/types";
import { useDispatch, useOrderStore } from "../store/useOrderStore";

function OrderStatus({ order, now }: { order: Order; now: Date }) {
  const dispatch = useDispatch();
  const p = progress(order, now.getTime());
  const where = order.mode === "pickup" ? "Pickup" : `Delivery to ${order.address}`;
  return (
    <section className="panel">
      <h2>Order {order.number}</h2>
      <p>
        {where} · {describe(order)} Total {money(order.totals.total)}.
      </p>
      <ol className="status-steps">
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
        <p>
          <button className="btn secondary" type="button" onClick={() => dispatch({ type: "order/cancel", number: order.number })}>
            Cancel this order
          </button>
        </p>
      )}
      <p className="success">
        {order.cancelled
          ? "This order was cancelled. Nothing was charged."
          : !p.cancellable && p.reached < p.steps.length - 1
            ? `To change this order now, call ${BUSINESS.phone}.`
            : ""}
      </p>
    </section>
  );
}

export function TrackPage() {
  const orders = useOrderStore((s) => s.orders);
  const now = useNow(30_000);
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");

  useEffect(() => {
    const n = new URLSearchParams(location.search).get("n");
    if (n) {
      setInput(n);
      setQuery(n);
    }
  }, []);

  const order = query ? orders[query.trim().toUpperCase()] : undefined;

  function submit(e: FormEvent) {
    e.preventDefault();
    setQuery(input);
  }

  return (
    <>
      <h1>Track your order</h1>
      <form className="checkout narrow" onSubmit={submit}>
        <label>
          Order number{" "}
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
      {order && now && <OrderStatus order={order} now={now} />}
      <p>
        <small>Orders are kept in this browser only (this is a test pizzeria).</small>
      </p>
    </>
  );
}
