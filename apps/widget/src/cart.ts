// Hand-off to the host website's own cart. The widget never stores a cart or places an
// order: a click on "Add to order" fires a `chatbot:add-to-cart` event on `window`, and
// the site adds the product to its cart. The site confirms by calling `preventDefault()`
// on the event (the event is cancelable), so the widget knows whether anything happened.
import type { ProductItem } from "./api";

export const ADD_TO_CART_EVENT = "chatbot:add-to-cart";

export interface AddToCartDetail {
  id: string;
  name: string;
  price: number;
  qty: number;
  url: string;
}

/** Ask the host site to add one unit of `item`; true when the site accepted it. */
export function addToHostCart(item: ProductItem, target: EventTarget = window): boolean {
  const price = Number.parseFloat(item.price);
  if (!Number.isFinite(price)) return false;
  const detail: AddToCartDetail = { id: item.sku, name: item.name, price, qty: 1, url: item.url };
  const event = new CustomEvent<AddToCartDetail>(ADD_TO_CART_EVENT, { detail, cancelable: true });
  return !target.dispatchEvent(event);
}

// Reading the cart back: before each message the widget fires `chatbot:get-order` on
// `window`; a site that wants the bot to see its cart and recent orders sets
// `event.detail.snapshot = {cart: [...], orders: [...]}` in its listener (dispatch is
// synchronous). The snapshot goes to the server with the message, for the view_order skill.
export const GET_ORDER_EVENT = "chatbot:get-order";
export const MAX_SNAPSHOT_CHARS = 20_000;

export interface GetOrderDetail {
  snapshot?: unknown;
}

/** The cart/orders snapshot the host site shares right now, as plain JSON; undefined if none. */
export function requestOrderSnapshot(
  target: EventTarget | undefined = typeof window === "undefined" ? undefined : window,
): Record<string, unknown> | undefined {
  if (!target) return undefined;
  const detail: GetOrderDetail = {};
  try {
    target.dispatchEvent(new CustomEvent<GetOrderDetail>(GET_ORDER_EVENT, { detail }));
    const snap = detail.snapshot;
    if (!snap || typeof snap !== "object" || Array.isArray(snap)) return undefined;
    const json = JSON.stringify(snap); // also drops functions and other non-JSON values
    return json.length <= MAX_SNAPSHOT_CHARS ? (JSON.parse(json) as Record<string, unknown>) : undefined;
  } catch {
    return undefined; // a failing site listener must not stop the message
  }
}

/** Only http(s) URLs may be opened from the card (the server sends the site's own pages). */
export function safeUrl(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const base = typeof window === "undefined" ? undefined : window.location.href;
    const parsed = new URL(url, base);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

export function formatPrice(price: string): string {
  const n = Number.parseFloat(price);
  return Number.isFinite(n) ? `$${n.toFixed(2)}` : price;
}
