/** Pure ordering rules: money, totals, hours and time slots, checkout validation and order
 * progress. No React, no storage: everything here is a function of its arguments. */

import { BUSINESS, READY_STEP } from "../data/business";
import type { CartLine, Mode, Order } from "./types";

export function money(n: number): string {
  return "$" + n.toFixed(2);
}

export function round2(n: number): number {
  return Math.round(n * 100) / 100;
}

// ----------------------------------------------------------------- totals
export interface Totals {
  subtotal: number;
  delivery: number;
  gst: number;
  qst: number;
  tip: number;
  total: number;
}

export function totals(cart: readonly CartLine[], mode: Mode, tipRate = 0): Totals {
  const subtotal = round2(cart.reduce((s, i) => s + i.price * i.qty, 0));
  const d = BUSINESS.delivery;
  const delivery = mode === "delivery" && subtotal > 0 && subtotal < d.freeFrom ? d.fee : 0;
  const taxable = subtotal + delivery;
  const gst = round2(taxable * BUSINESS.gst);
  const qst = round2(taxable * BUSINESS.qst);
  const tip = round2(subtotal * tipRate);
  return { subtotal, delivery, gst, qst, tip, total: round2(subtotal + delivery + gst + qst + tip) };
}

export function itemCount(cart: readonly CartLine[]): number {
  return cart.reduce((s, i) => s + i.qty, 0);
}

// --------------------------------------------------------- hours & slots
const DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

/** Online-ordering window of a day, in minutes since midnight, or null when closed. */
export function orderWindow(d: Date): { open: number; close: number } | null {
  if (BUSINESS.closedDates.includes(`${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`)) return null;
  const w = BUSINESS.orderHours[d.getDay()];
  return w ? { open: w[0], close: w[1] } : null;
}

function minutesOf(d: Date): number {
  return d.getHours() * 60 + d.getMinutes();
}

export function canOrderNow(now: Date): boolean {
  const w = orderWindow(now);
  const m = minutesOf(now);
  return !!w && m >= w.open && m <= w.close;
}

export interface SlotGroup {
  label: string;
  slots: { value: string; label: string }[];
}

/** Times a visitor can schedule for: today (from now + lead time) and the next few days. */
export function slotOptions(now: Date): SlotGroup[] {
  const groups: SlotGroup[] = [];
  const step = BUSINESS.slotMinutes;
  for (let offset = 0; offset <= BUSINESS.scheduleDaysAhead; offset++) {
    const day = new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset);
    const w = orderWindow(day);
    if (!w) continue;
    let start = w.open;
    if (offset === 0) start = Math.max(start, Math.ceil((minutesOf(now) + BUSINESS.leadMinutes) / step) * step);
    const slots = [];
    for (let m = start; m <= w.close; m += step) {
      const at = new Date(day.getTime());
      at.setHours(Math.floor(m / 60), m % 60, 0, 0);
      slots.push({ value: at.toISOString(), label: `${Math.floor(m / 60)}:${pad2(m % 60)}` });
    }
    if (slots.length) {
      const label =
        offset === 0 ? "Today" : offset === 1 ? "Tomorrow" : `${DAY_NAMES[day.getDay()]} ${day.getDate()}`;
      groups.push({ label, slots });
    }
  }
  return groups;
}

// --------------------------------------------------------------- checkout
export interface CheckoutForm {
  mode: Mode;
  name: string;
  phone: string;
  address: string;
  postal: string;
  when: string;
}

/** The first problem with this checkout, in words for the visitor, or null when it can be placed. */
export function validate(cart: readonly CartLine[], f: CheckoutForm): string | null {
  const d = BUSINESS.delivery;
  if (!cart.length) return "Your order is empty.";
  if (!f.name.trim()) return "Please enter your name.";
  if (f.phone.replace(/\D/g, "").length < 10) return "Please enter a 10-digit phone number.";
  if (!f.when) return "Online ordering is closed for now and there is no time left to schedule. See our hours.";
  if (f.mode === "delivery") {
    const postal = f.postal.toUpperCase().replace(/\s/g, "");
    if (!f.address.trim()) return "Please enter a street address for delivery.";
    if (!/^[A-Z]\d[A-Z]\d[A-Z]\d$/.test(postal)) return "Please enter a valid postal code, like G1K 3B2.";
    if (!d.prefixes.includes(postal.slice(0, 3))) {
      return `Sorry, ${postal.slice(0, 3)} is outside our delivery area (${d.prefixes.join(", ")}). Choose pickup instead.`;
    }
    const sub = totals(cart, "delivery").subtotal;
    if (sub < d.minimum) {
      return `Delivery needs a subtotal of at least ${money(d.minimum)} (yours is ${money(sub)}).`;
    }
  }
  return null;
}

export function newOrderNumber(random: () => number = Math.random): string {
  return BUSINESS.orderPrefix + String(Math.floor(10000 + random() * 90000));
}

/** When the order will be ready, in words. */
export function describe(order: Pick<Order, "mode" | "when">): string {
  if (order.when === "asap") return order.mode === "pickup" ? BUSINESS.pickupEta : BUSINESS.delivery.eta;
  const at = new Date(order.when).toLocaleString([], { weekday: "long", hour: "2-digit", minute: "2-digit" });
  return `${order.mode === "pickup" ? "Pickup" : "Delivery"} scheduled for ${at}.`;
}

// --------------------------------------------------------------- progress
export interface Progress {
  steps: ReadonlyArray<readonly [string, number]>;
  reached: number;
  status: string;
  cancellable: boolean;
}

/** Where an order is at time ``now`` (ms): the step reached, its label, and whether the visitor
 * can still cancel it themselves. */
export function progress(order: Order, now: number): Progress {
  const steps = BUSINESS.steps[order.mode];
  let start = new Date(order.createdAt).getTime();
  if (order.when !== "asap") start = new Date(order.when).getTime() - steps[READY_STEP][1] * 60000;
  const elapsed = (now - start) / 60000;
  let reached = 0;
  steps.forEach((s, i) => {
    if (elapsed >= s[1]) reached = i;
  });
  const age = (now - new Date(order.createdAt).getTime()) / 60000;
  return {
    steps,
    reached,
    status: order.cancelled ? "Cancelled" : steps[reached][0],
    cancellable: !order.cancelled && age <= BUSINESS.cancelWindowMinutes,
  };
}
