// Thin client for the Chat API: session, SSE chat stream, feedback.

export interface Branding {
  bot_name: string;
  primary_color: string;
  position: "bottom-right" | "bottom-left";
  greeting: string;
  accent_color?: string | null;
  header_color?: string | null;
  surface_color?: string | null;
  heading_font?: "system" | "serif";
  corner_radius?: number;
}

export interface Session {
  session_token: string;
  expires_in: number;
  conversation_id: string;
  branding: Branding;
  languages: string[];
}

export interface CitationRef {
  n: number;
  title: string;
  url: string;
}

export interface FinalEvent {
  message_id: string;
  text: string;
  citations: CitationRef[];
  grounded: boolean;
}

/** A product the bot suggested; price is a decimal string from the site, e.g. "13.50". */
export interface ProductItem {
  sku: string;
  name: string;
  price: string;
  url: string;
}

export interface ProductsEvent {
  items: ProductItem[];
  checkout_url: string | null;
}

export type ChatEvent =
  | { event: "token"; data: { text: string } }
  | { event: "status"; data: { tool: string } }
  | { event: "products"; data: ProductsEvent }
  | { event: "final"; data: FinalEvent }
  | { event: "error"; data: { message: string } };

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

/** The API base URL from the script's data-api-url, resolved against the page ("/" = the
 * page's own origin), without a trailing slash; "" when missing or not http(s). */
export function resolveApiUrl(raw: string | undefined, pageUrl: string): string {
  if (!raw?.trim()) return "";
  try {
    const url = new URL(raw.trim(), pageUrl);
    if (url.protocol !== "http:" && url.protocol !== "https:") return "";
    return url.href.replace(/\/+$/, "");
  } catch {
    return "";
  }
}

export async function createSession(apiUrl: string, widgetKey: string): Promise<Session> {
  const resp = await fetch(`${apiUrl}/v1/session`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ widget_key: widgetKey, locale: navigator.language }),
  });
  if (!resp.ok) throw new ApiError(resp.status, "session refused");
  return (await resp.json()) as Session;
}

/** The tenant's look, so the launcher matches the site before any chat (no session made). */
export async function fetchBranding(apiUrl: string, widgetKey: string): Promise<Branding> {
  const resp = await fetch(`${apiUrl}/v1/branding?widget_key=${encodeURIComponent(widgetKey)}`);
  if (!resp.ok) throw new ApiError(resp.status, "branding refused");
  return ((await resp.json()) as { branding: Branding }).branding;
}

/** Parse an SSE byte stream into events. Exported for tests. */
export async function* parseSse(body: ReadableStream<Uint8Array>): AsyncGenerator<ChatEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (value) buffer += decoder.decode(value, { stream: true });
    let idx: number;
    while ((idx = buffer.indexOf("\n\n")) !== -1) {
      const block = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      let event = "message";
      let data = "";
      for (const line of block.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (data) {
        try {
          yield { event, data: JSON.parse(data) } as ChatEvent;
        } catch {
          /* ignore malformed event */
        }
      }
    }
    if (done) return;
  }
}

export async function* streamChat(
  apiUrl: string,
  token: string,
  message: string,
  signal?: AbortSignal,
  order?: Record<string, unknown>,
): AsyncGenerator<ChatEvent> {
  const resp = await fetch(`${apiUrl}/v1/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify(order ? { message, order } : { message }),
    signal,
  });
  if (!resp.ok || !resp.body) throw new ApiError(resp.status, "chat failed");
  yield* parseSse(resp.body);
}

export async function sendFeedback(
  apiUrl: string,
  token: string,
  messageId: string,
  rating: 1 | -1,
): Promise<void> {
  await fetch(`${apiUrl}/v1/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify({ message_id: messageId, rating }),
  });
}
