/** The two window events the chatbot widget uses to talk to this site (see SKILLS.md).
 *
 *  - ``chatbot:add-to-cart`` {id, name, price, qty}: fired by the widget's "Add to order" button,
 *    only after the visitor's click. The site adds the product to its own cart, at its own
 *    menu price, and calls preventDefault() to confirm. Unknown products are ignored.
 *  - ``chatbot:get-order``: fired before each chat message. The site fills
 *    ``event.detail.snapshot`` with the cart and latest orders so the bot can answer about them.
 *    Only items, totals and status are shared: never the name, phone, address or notes. */

import { findProduct } from "../data/menu";
import type { OrderStore } from "./orderStore";
import { progress } from "./rules";
import type { CartLine } from "./types";

export const ADD_TO_CART_EVENT = "chatbot:add-to-cart";
export const GET_ORDER_EVENT = "chatbot:get-order";
const ID_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$/;
const MAX_ORDERS_SHARED = 5;

function line(i: CartLine) {
  return { id: i.id, name: i.name, price: i.price, qty: i.qty };
}

export function orderSnapshot(store: OrderStore, now: number) {
  const { cart, orders } = store.getState();
  return {
    cart: cart.map(line),
    orders: Object.values(orders)
      .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
      .slice(0, MAX_ORDERS_SHARED)
      .map((o) => {
        const p = progress(o, now);
        return {
          number: o.number,
          placed_at: o.createdAt,
          mode: o.mode,
          when: o.when,
          status: p.status,
          cancellable: p.cancellable,
          items: o.items.map(line),
          total: o.totals.total,
        };
      }),
  };
}

/** Listens for the widget's events; returns a function that stops listening. */
export function installChatbotBridge(
  store: OrderStore,
  target: Window,
  now: () => number = Date.now,
): () => void {
  const onAdd = (e: Event) => {
    const d = ((e as CustomEvent).detail ?? {}) as { id?: unknown; qty?: unknown };
    if (typeof d.id !== "string" || !ID_RE.test(d.id)) return;
    const product = findProduct(d.id);
    if (!product) return; // not on our menu: the widget tells the visitor it was not added
    const qty = typeof d.qty === "number" && Number.isInteger(d.qty) && d.qty > 0 ? Math.min(d.qty, 20) : 1;
    store.dispatch({ type: "cart/add", line: { id: product.id, name: product.name, price: product.price }, qty });
    e.preventDefault();
  };
  const onGetOrder = (e: Event) => {
    const detail = (e as CustomEvent).detail as { snapshot?: unknown } | null;
    if (!detail || typeof detail !== "object") return;
    detail.snapshot = orderSnapshot(store, now());
  };
  target.addEventListener(ADD_TO_CART_EVENT, onAdd);
  target.addEventListener(GET_ORDER_EVENT, onGetOrder);
  return () => {
    target.removeEventListener(ADD_TO_CART_EVENT, onAdd);
    target.removeEventListener(GET_ORDER_EVENT, onGetOrder);
  };
}
