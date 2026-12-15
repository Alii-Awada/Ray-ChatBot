import type { Totals } from "./rules";

export type Mode = "pickup" | "delivery";

export interface CartLine {
  id: string;
  name: string;
  price: number;
  qty: number;
}

export interface Order {
  number: string;
  createdAt: string; // ISO time
  mode: Mode;
  when: string; // "asap" or an ISO time
  name: string;
  phone: string;
  address: string;
  notes: string;
  items: CartLine[];
  totals: Totals;
  cancelled: boolean;
}

export interface Toast {
  id: number;
  text: string;
}

export interface OrderState {
  cart: CartLine[];
  orders: Record<string, Order>;
  toast: Toast | null;
}

export type Action =
  | { type: "cart/add"; line: Omit<CartLine, "qty">; qty?: number }
  | { type: "cart/setQty"; id: string; qty: number }
  | { type: "order/place"; order: Order }
  | { type: "order/cancel"; number: string }
  | { type: "toast/hide"; id: number }
  | { type: "sync"; cart: CartLine[]; orders: Record<string, Order> };
