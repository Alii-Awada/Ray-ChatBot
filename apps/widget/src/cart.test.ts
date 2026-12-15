import { describe, expect, it } from "vitest";
import {
  ADD_TO_CART_EVENT,
  type AddToCartDetail,
  GET_ORDER_EVENT,
  type GetOrderDetail,
  MAX_SNAPSHOT_CHARS,
  addToHostCart,
  formatPrice,
  requestOrderSnapshot,
  safeUrl,
} from "./cart";

const LATTE = { sku: "latte", name: "Latte", price: "4.75", url: "http://localhost:8080/menu" };

describe("addToHostCart", () => {
  it("hands the product to the site and reports whether the site accepted it", () => {
    const site = new EventTarget();
    const seen: AddToCartDetail[] = [];
    expect(addToHostCart(LATTE, site)).toBe(false); // nobody listening: nothing was added

    site.addEventListener(ADD_TO_CART_EVENT, (e) => {
      seen.push((e as CustomEvent<AddToCartDetail>).detail);
      e.preventDefault(); // the site's way of saying "added"
    });
    expect(addToHostCart(LATTE, site)).toBe(true);
    expect(seen).toEqual([
      { id: "latte", name: "Latte", price: 4.75, qty: 1, url: "http://localhost:8080/menu" },
    ]);
  });

  it("refuses an unreadable price", () => {
    const site = new EventTarget();
    site.addEventListener(ADD_TO_CART_EVENT, (e) => e.preventDefault());
    expect(addToHostCart({ ...LATTE, price: "free" }, site)).toBe(false);
  });
});

describe("safeUrl and formatPrice", () => {
  it("only lets http(s) URLs through", () => {
    expect(safeUrl("http://localhost:8080/order")).toBe("http://localhost:8080/order");
    expect(safeUrl("javascript:alert(1)")).toBeNull();
    expect(safeUrl(null)).toBeNull();
  });

  it("formats prices", () => {
    expect(formatPrice("13.5")).toBe("$13.50");
  });
});

describe("requestOrderSnapshot", () => {
  const share = (snapshot: unknown) => {
    const site = new EventTarget();
    site.addEventListener(GET_ORDER_EVENT, (e) => {
      (e as CustomEvent<GetOrderDetail>).detail.snapshot = snapshot;
    });
    return site;
  };

  it("returns what the site shares right now, as plain JSON", () => {
    const cart = { cart: [{ id: "latte", name: "Latte", price: 4.75, qty: 2 }], orders: [], fn: () => 1 };
    expect(requestOrderSnapshot(share(cart))).toEqual({
      cart: [{ id: "latte", name: "Latte", price: 4.75, qty: 2 }],
      orders: [],
    });
  });

  it("sends nothing when the site shares nothing, junk or too much", () => {
    expect(requestOrderSnapshot(new EventTarget())).toBeUndefined();
    expect(requestOrderSnapshot(share("cart"))).toBeUndefined();
    expect(requestOrderSnapshot(share([1, 2]))).toBeUndefined();
    expect(requestOrderSnapshot(share({ cart: "x".repeat(MAX_SNAPSHOT_CHARS) }))).toBeUndefined();
    expect(requestOrderSnapshot(undefined)).toBeUndefined();
  });
});
