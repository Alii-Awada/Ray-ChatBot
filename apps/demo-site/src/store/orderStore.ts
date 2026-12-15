/** The order store: one source of truth for the cart, placed orders and the toast.
 *
 * State changes only through ``dispatch(action)``, which runs the pure ``reducer`` and then
 * persists the cart and orders to localStorage (this test pizzeria has no server: nothing is
 * sent anywhere and nothing is charged). Components read it with ``useOrderStore`` (React's
 * useSyncExternalStore); code outside React, such as the chatbot bridge, uses ``getState`` and
 * ``dispatch`` directly. */

import type { Action, CartLine, Order, OrderState } from "./types";

export const CART_KEY = "ff-cart";
export const ORDERS_KEY = "ff-orders";
const MAX_QTY = 99;

export const EMPTY_STATE: OrderState = Object.freeze({ cart: [], orders: {}, toast: null }) as OrderState;

let toastIds = 0;

export function reducer(state: OrderState, action: Action): OrderState {
  switch (action.type) {
    case "cart/add": {
      const qty = Math.max(1, Math.min(MAX_QTY, Math.floor(action.qty ?? 1)));
      const existing = state.cart.find((i) => i.id === action.line.id);
      const cart = existing
        ? state.cart.map((i) => (i === existing ? { ...i, qty: Math.min(MAX_QTY, i.qty + qty) } : i))
        : [...state.cart, { ...action.line, qty }];
      return { ...state, cart, toast: { id: ++toastIds, text: `${action.line.name} added to your order` } };
    }
    case "cart/setQty": {
      const qty = Math.min(MAX_QTY, Math.floor(action.qty));
      const cart = state.cart
        .map((i) => (i.id === action.id ? { ...i, qty } : i))
        .filter((i) => i.qty > 0);
      return { ...state, cart };
    }
    case "order/place":
      return { ...state, cart: [], orders: { ...state.orders, [action.order.number]: action.order } };
    case "order/cancel": {
      const order = state.orders[action.number];
      if (!order || order.cancelled) return state;
      return { ...state, orders: { ...state.orders, [action.number]: { ...order, cancelled: true } } };
    }
    case "toast/hide":
      return state.toast?.id === action.id ? { ...state, toast: null } : state;
    case "sync":
      return { ...state, cart: action.cart, orders: action.orders };
  }
}

// ------------------------------------------------------------- persistence
function isLine(x: unknown): x is CartLine {
  const l = x as CartLine;
  return !!l && typeof l.id === "string" && typeof l.name === "string" &&
    Number.isFinite(l.price) && Number.isInteger(l.qty) && l.qty > 0;
}

function read<T>(storage: Storage | null, key: string, ok: (v: unknown) => v is T, fallback: T): T {
  try {
    const raw = storage?.getItem(key);
    const value: unknown = raw ? JSON.parse(raw) : fallback;
    return ok(value) ? value : fallback;
  } catch {
    return fallback;
  }
}

const isCart = (v: unknown): v is CartLine[] => Array.isArray(v) && v.every(isLine);
const isOrders = (v: unknown): v is Record<string, Order> =>
  !!v && typeof v === "object" && !Array.isArray(v) &&
  Object.values(v as object).every((o) => !!o && typeof (o as Order).number === "string" && Array.isArray((o as Order).items));

export function loadPersisted(storage: Storage | null): Pick<OrderState, "cart" | "orders"> {
  return {
    cart: read(storage, CART_KEY, isCart, []),
    orders: read(storage, ORDERS_KEY, isOrders, {}),
  };
}

// ------------------------------------------------------------------- store
export interface OrderStore {
  getState(): OrderState;
  dispatch(action: Action): void;
  subscribe(listener: () => void): () => void;
}

export function createOrderStore(storage: Storage | null): OrderStore {
  let state: OrderState = { ...loadPersisted(storage), toast: null };
  const listeners = new Set<() => void>();

  function persist(prev: OrderState): void {
    try {
      if (state.cart !== prev.cart) storage?.setItem(CART_KEY, JSON.stringify(state.cart));
      if (state.orders !== prev.orders) storage?.setItem(ORDERS_KEY, JSON.stringify(state.orders));
    } catch {
      // storage full or blocked: the session still works, it just is not remembered
    }
  }

  return {
    getState: () => state,
    dispatch(action) {
      const prev = state;
      state = reducer(state, action);
      if (state === prev) return;
      if (action.type !== "sync") persist(prev);
      listeners.forEach((l) => l());
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

function browserStorage(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

/** The page's store. During prerendering there is no window: it starts (and stays) empty. */
export const orderStore = createOrderStore(browserStorage());

/** Keeps this tab in step when another tab changes the cart or orders. */
export function syncAcrossTabs(store: OrderStore, target: Window): () => void {
  const onStorage = (e: StorageEvent) => {
    if (e.key !== CART_KEY && e.key !== ORDERS_KEY) return;
    store.dispatch({ type: "sync", ...loadPersisted(target.localStorage) });
  };
  target.addEventListener("storage", onStorage);
  return () => target.removeEventListener("storage", onStorage);
}
