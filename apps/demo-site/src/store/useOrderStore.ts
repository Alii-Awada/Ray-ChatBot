import { useSyncExternalStore } from "react";
import { EMPTY_STATE, orderStore, type OrderStore } from "./orderStore";
import type { Action, OrderState } from "./types";

/** Reads a slice of the order store and re-renders when it changes. The selector must return
 * a value from the state (or a primitive), not a new object, or every render looks like a change.
 * The prerendered HTML and the first browser render use the empty state, so hydration matches;
 * React then re-renders with the visitor's saved cart. */
export function useOrderStore<T>(selector: (s: OrderState) => T, store: OrderStore = orderStore): T {
  return useSyncExternalStore(
    store.subscribe,
    () => selector(store.getState()),
    () => selector(EMPTY_STATE),
  );
}

export function useDispatch(store: OrderStore = orderStore): (action: Action) => void {
  return store.dispatch;
}
