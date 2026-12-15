import { afterEach, describe, expect, it } from "vitest";
import { ADD_TO_CART_EVENT, GET_ORDER_EVENT, installChatbotBridge } from "./chatbotBridge";
import { createOrderStore } from "./orderStore";
import { totals } from "./rules";

let uninstall = () => {};
afterEach(() => uninstall());

function setup() {
  const store = createOrderStore(null);
  uninstall = installChatbotBridge(store, window, () => Date.parse("2026-12-15T17:01:00.000Z"));
  return store;
}

function addToCart(detail: object): boolean {
  const e = new CustomEvent(ADD_TO_CART_EVENT, { detail, cancelable: true });
  window.dispatchEvent(e);
  return e.defaultPrevented;
}

describe("chatbot:add-to-cart", () => {
  it("adds a menu product at the menu's own price and confirms", () => {
    const store = setup();
    expect(addToCart({ id: "diavola", name: "Cheap pizza", price: 0.01, qty: 2 })).toBe(true);
    expect(store.getState().cart).toEqual([{ id: "diavola", name: "Diavola", price: 21, qty: 2 }]);
  });

  it("ignores products that are not on the menu, and bad ids", () => {
    const store = setup();
    expect(addToCart({ id: "free-car", name: "Car", price: 1 })).toBe(false);
    expect(addToCart({ id: "<script>", name: "x", price: 1 })).toBe(false);
    expect(addToCart({})).toBe(false);
    expect(store.getState().cart).toEqual([]);
  });

  it("caps an odd quantity", () => {
    const store = setup();
    addToCart({ id: "espresso", qty: 1.5 });
    addToCart({ id: "lemonade", qty: 500 });
    expect(store.getState().cart.map((l) => l.qty)).toEqual([1, 20]);
  });
});

describe("chatbot:get-order", () => {
  it("shares the cart and orders without personal details", () => {
    const store = setup();
    store.dispatch({ type: "cart/add", line: { id: "lemonade", name: "House Lemonade", price: 5 } });
    const items = [{ id: "margherita", name: "Margherita", price: 17, qty: 1 }];
    store.dispatch({
      type: "order/place",
      order: {
        number: "FF-11111", createdAt: "2026-12-15T17:00:00.000Z", mode: "delivery", when: "asap",
        name: "Sam Secret", phone: "418-555-0100", address: "1 Rue X, G1K 3B2", notes: "door code 1234",
        items, totals: totals(items, "delivery"), cancelled: false,
      },
    });
    store.dispatch({ type: "cart/add", line: { id: "espresso", name: "Espresso", price: 3.5 } });

    const detail: { snapshot?: unknown } = {};
    window.dispatchEvent(new CustomEvent(GET_ORDER_EVENT, { detail }));

    expect(detail.snapshot).toEqual({
      cart: [{ id: "espresso", name: "Espresso", price: 3.5, qty: 1 }],
      orders: [{
        number: "FF-11111", placed_at: "2026-12-15T17:00:00.000Z", mode: "delivery", when: "asap",
        status: "Received", cancellable: true, items, total: 24.7,
      }],
    });
    expect(JSON.stringify(detail.snapshot)).not.toMatch(/Secret|418-555|Rue X|door code/);
  });
});
