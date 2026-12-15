import { describe, expect, it, vi } from "vitest";
import { CART_KEY, createOrderStore, EMPTY_STATE, ORDERS_KEY, reducer } from "./orderStore";
import { totals } from "./rules";
import type { Order } from "./types";

const LATTE = { id: "lemonade", name: "House Lemonade", price: 5 };

function memoryStorage(seed: Record<string, string> = {}): Storage {
  const data = new Map(Object.entries(seed));
  return {
    get length() { return data.size; },
    clear: () => data.clear(),
    getItem: (k) => data.get(k) ?? null,
    key: (i) => [...data.keys()][i] ?? null,
    removeItem: (k) => void data.delete(k),
    setItem: (k, v) => void data.set(k, String(v)),
  };
}

const ORDER: Order = {
  number: "FF-12345", createdAt: "2026-12-15T17:00:00.000Z", mode: "pickup", when: "asap",
  name: "Sam", phone: "418-555-0100", address: "", notes: "", items: [{ ...LATTE, qty: 2 }],
  totals: totals([{ ...LATTE, qty: 2 }], "pickup"), cancelled: false,
};

describe("reducer", () => {
  it("adds a product, then raises its quantity, and shows a toast", () => {
    let s = reducer(EMPTY_STATE, { type: "cart/add", line: LATTE });
    s = reducer(s, { type: "cart/add", line: LATTE, qty: 2 });
    expect(s.cart).toEqual([{ ...LATTE, qty: 3 }]);
    expect(s.toast?.text).toBe("House Lemonade added to your order");
  });

  it("removes a line when its quantity reaches 0", () => {
    const s = reducer(EMPTY_STATE, { type: "cart/add", line: LATTE });
    expect(reducer(s, { type: "cart/setQty", id: LATTE.id, qty: 0 }).cart).toEqual([]);
  });

  it("empties the cart when an order is placed, and cancels it once", () => {
    let s = reducer(EMPTY_STATE, { type: "cart/add", line: LATTE });
    s = reducer(s, { type: "order/place", order: ORDER });
    expect(s.cart).toEqual([]);
    s = reducer(s, { type: "order/cancel", number: "FF-12345" });
    expect(s.orders["FF-12345"].cancelled).toBe(true);
    expect(reducer(s, { type: "order/cancel", number: "FF-12345" })).toBe(s);
  });

  it("does not mutate the previous state", () => {
    const s = reducer(EMPTY_STATE, { type: "cart/add", line: LATTE });
    reducer(s, { type: "cart/setQty", id: LATTE.id, qty: 5 });
    expect(s.cart[0].qty).toBe(1);
  });
});

describe("createOrderStore", () => {
  it("persists the cart and orders, and notifies subscribers", () => {
    const storage = memoryStorage();
    const store = createOrderStore(storage);
    const listener = vi.fn();
    store.subscribe(listener);
    store.dispatch({ type: "cart/add", line: LATTE });
    store.dispatch({ type: "order/place", order: ORDER });
    expect(listener).toHaveBeenCalledTimes(2);
    expect(JSON.parse(storage.getItem(CART_KEY)!)).toEqual([]);
    expect(Object.keys(JSON.parse(storage.getItem(ORDERS_KEY)!))).toEqual(["FF-12345"]);
    expect(createOrderStore(storage).getState().orders["FF-12345"].number).toBe("FF-12345");
  });

  it("ignores corrupt or tampered storage", () => {
    const store = createOrderStore(memoryStorage({ [CART_KEY]: "{not json", [ORDERS_KEY]: '[{"x":1}]' }));
    expect(store.getState().cart).toEqual([]);
    expect(store.getState().orders).toEqual({});
    const bad = createOrderStore(memoryStorage({ [CART_KEY]: '[{"id":"a","name":"A","price":"free","qty":1}]' }));
    expect(bad.getState().cart).toEqual([]);
  });

  it("works without storage (prerendering)", () => {
    const store = createOrderStore(null);
    store.dispatch({ type: "cart/add", line: LATTE });
    expect(store.getState().cart).toHaveLength(1);
  });
});
