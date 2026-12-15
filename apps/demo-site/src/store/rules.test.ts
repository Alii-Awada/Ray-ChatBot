import { describe as group, expect, it } from "vitest";
import { canOrderNow, newOrderNumber, orderWindow, progress, slotOptions, totals, validate } from "./rules";
import type { CartLine, Order } from "./types";

const PIZZA: CartLine = { id: "margherita", name: "Margherita", price: 17, qty: 1 };
const FORM = { mode: "pickup" as const, name: "Sam", phone: "418-555-0100", address: "", postal: "", when: "asap" };

group("totals", () => {
  it("adds GST and QST, and a tip on the subtotal only", () => {
    expect(totals([{ ...PIZZA, qty: 2 }], "pickup", 0.15)).toEqual({
      subtotal: 34, delivery: 0, gst: 1.7, qst: 3.39, tip: 5.1, total: 44.19,
    });
  });

  it("charges delivery under $50 and taxes it", () => {
    const t = totals([{ ...PIZZA, qty: 2 }], "delivery");
    expect(t.delivery).toBe(4.49);
    expect(t.gst).toBe(1.92);
  });

  it("delivers free from $50", () => {
    expect(totals([{ ...PIZZA, qty: 3 }], "delivery").delivery).toBe(0);
  });
});

group("hours", () => {
  it("is closed on Mondays and holidays", () => {
    expect(orderWindow(new Date(2026, 11, 14))).toBeNull(); // Monday
    expect(orderWindow(new Date(2026, 11, 25))).toBeNull(); // Christmas, a Friday
    expect(orderWindow(new Date(2026, 11, 18))).toEqual({ open: 690, close: 1350 }); // Friday
  });

  it("takes orders only inside the window", () => {
    expect(canOrderNow(new Date(2026, 11, 15, 12, 0))).toBe(true); // Tuesday noon
    expect(canOrderNow(new Date(2026, 11, 15, 21, 15))).toBe(false); // after 21:00
  });

  it("offers slots from now + 30 minutes, up to 3 days ahead, skipping closed days", () => {
    const groups = slotOptions(new Date(2026, 11, 13, 19, 50)); // Sunday 19:50
    expect(groups.map((g) => g.label)).toEqual(["Today", "Tuesday 15", "Wednesday 16"]);
    expect(groups[0].slots[0].label).toBe("20:30");
  });
});

group("validate", () => {
  it("accepts a complete pickup order", () => {
    expect(validate([PIZZA], FORM)).toBeNull();
  });

  it("explains the first problem", () => {
    expect(validate([], FORM)).toBe("Your order is empty.");
    expect(validate([PIZZA], { ...FORM, phone: "555" })).toMatch(/10-digit/);
    expect(validate([PIZZA], { ...FORM, when: "" })).toMatch(/closed/);
  });

  it("checks the delivery area and minimum", () => {
    const delivery = { ...FORM, mode: "delivery" as const, address: "1 Rue X" };
    expect(validate([{ ...PIZZA, qty: 2 }], { ...delivery, postal: "H2T 1Z9" })).toMatch(/outside our delivery area/);
    expect(validate([PIZZA], { ...delivery, postal: "G1K 3B2" })).toMatch(/at least \$25.00/);
    expect(validate([{ ...PIZZA, qty: 2 }], { ...delivery, postal: "g1k3b2" })).toBeNull();
  });
});

group("orders", () => {
  it("numbers orders with the FF- prefix", () => {
    expect(newOrderNumber(() => 0.5)).toBe("FF-55000");
  });

  const order = (over: Partial<Order> = {}): Order => ({
    number: "FF-10000", createdAt: "2026-12-15T17:00:00.000Z", mode: "pickup", when: "asap",
    name: "Sam", phone: "", address: "", notes: "", items: [PIZZA],
    totals: totals([PIZZA], "pickup"), cancelled: false, ...over,
  });
  const at = (min: number) => Date.parse("2026-12-15T17:00:00.000Z") + min * 60000;

  it("moves through the steps and can be cancelled for 3 minutes", () => {
    expect(progress(order(), at(1))).toMatchObject({ status: "Received", cancellable: true });
    expect(progress(order(), at(5))).toMatchObject({ status: "In the oven", cancellable: false });
    expect(progress(order({ mode: "delivery" }), at(25)).status).toBe("Out for delivery");
  });

  it("starts a scheduled order before its time", () => {
    const later = order({ when: "2026-12-15T19:00:00.000Z" });
    expect(progress(later, at(30)).status).toBe("Received");
    expect(progress(later, at(120)).status).toBe("Ready for pickup");
  });

  it("reports cancelled orders", () => {
    expect(progress(order({ cancelled: true }), at(1))).toMatchObject({ status: "Cancelled", cancellable: false });
  });
});
