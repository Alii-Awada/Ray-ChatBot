// Temporary chat memory for one browser tab.
//
// The chat (session token, messages, open/closed) is kept in sessionStorage, so it follows
// the visitor from page to page of the site and is gone when the tab is closed. A page
// refresh starts a new chat on purpose: `startFresh()` clears the memory on a reload.
// The server keeps the conversation itself; while the restored token is valid the bot
// still sees the earlier turns.
import type { CitationRef, ProductsEvent, Session } from "./api";

export interface ChatMessage {
  id: string;
  role: "user" | "bot";
  text: string;
  citations?: CitationRef[];
  final?: boolean;
  messageId?: string;
  rating?: 1 | -1;
  offer?: ProductsEvent;
  added?: Record<string, number | "failed">; // per sku: units added to the site's cart
}

export interface ChatMemory {
  session: Session | null;
  expiresAt: number; // ms epoch; the session is reused only before this
  messages: ChatMessage[];
  open: boolean;
}

/** Keeps storage bounded; the server only sends the last few turns to the model anyway. */
export const MAX_MESSAGES = 60;
export const INTERRUPTED_TEXT = "This answer was interrupted when the page changed.";

type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;

const keyFor = (widgetKey: string) => `chatbot:${widgetKey}`;

/** sessionStorage, or null where it is blocked (privacy settings, sandboxed frames). */
export function tabStorage(): Store | null {
  try {
    return typeof sessionStorage === "undefined" ? null : sessionStorage;
  } catch {
    return null;
  }
}

/** True when this page load is a refresh (F5, reload button, location.reload()). */
export function isReload(): boolean {
  try {
    const nav = performance.getEntriesByType("navigation")[0] as PerformanceNavigationTiming | undefined;
    return nav?.type === "reload";
  } catch {
    return false;
  }
}

export function clearChat(widgetKey: string, store: Store | null = tabStorage()): void {
  try {
    store?.removeItem(keyFor(widgetKey));
  } catch {
    /* storage unavailable: nothing to clear */
  }
}

/** Forget the chat on a refresh; keep it on any other navigation. Call once per page load. */
export function startFresh(widgetKey: string, reload = isReload(), store: Store | null = tabStorage()): void {
  if (reload) clearChat(widgetKey, store);
}

export function saveChat(widgetKey: string, memory: ChatMemory, store: Store | null = tabStorage()): void {
  const kept = { ...memory, messages: memory.messages.slice(-MAX_MESSAGES) };
  try {
    store?.setItem(keyFor(widgetKey), JSON.stringify(kept));
  } catch {
    /* quota exceeded or storage blocked: the chat still works, it just won't follow the visitor */
  }
}

/**
 * The chat saved by an earlier page of this tab, or null. An expired session is dropped
 * (the next message opens a new one), and a reply cut off by leaving the page is replaced
 * with a short note.
 */
export function loadChat(widgetKey: string, now = Date.now(), store: Store | null = tabStorage()): ChatMemory | null {
  let raw: string | null = null;
  try {
    raw = store?.getItem(keyFor(widgetKey)) ?? null;
  } catch {
    return null;
  }
  if (!raw) return null;
  let data: Partial<ChatMemory>;
  try {
    data = JSON.parse(raw) as Partial<ChatMemory>;
  } catch {
    return null;
  }
  if (!data || !Array.isArray(data.messages)) return null;
  const live = data.session && typeof data.expiresAt === "number" && now < data.expiresAt;
  const messages = data.messages
    .filter((m) => m && (m.role === "user" || m.role === "bot") && typeof m.text === "string")
    // Streamed text is only sanitized by the final event, so a cut-off reply is not shown.
    .map((m) =>
      m.role === "bot" && !m.final ? { id: m.id, role: m.role, text: INTERRUPTED_TEXT, final: true } : m,
    );
  return {
    session: live ? (data.session as Session) : null,
    expiresAt: live ? (data.expiresAt as number) : 0,
    messages,
    open: data.open === true,
  };
}
