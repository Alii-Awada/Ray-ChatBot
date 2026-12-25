import { useEffect, useRef, useState } from "preact/hooks";
import type { Session } from "./api";
import { createSession, fetchBranding, sendFeedback, streamChat } from "./api";
import { addToHostCart, formatPrice, requestOrderSnapshot, safeUrl } from "./cart";
import { type ChatMessage as Message, loadChat, saveChat } from "./memory";
import { segment } from "./render";
import { DARK_VARS, hostIsDark, loadTheme, saveTheme, themeVars } from "./styles";

const ChatIcon = () => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"
    stroke-linejoin="round" aria-hidden="true">
    <path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-4.9A8 8 0 1 1 21 12z" />
    <path d="M8.5 11h.01M12 11h.01M15.5 11h.01" stroke-width="2.6" />
  </svg>
);

const STATUS_TEXT: Record<string, string> = {
  site_search: "Searching the site…",
  page_navigator: "Finding the right page…",
  handoff: "Looking up support options…",
  suggest_items: "Looking at the menu…",
  view_order: "Checking your order…",
};

/** "Add to order" card: each click hands one product to the site's own cart. */
function OrderCard({ msg, onAdd }: { msg: Message; onAdd: (sku: string) => void }) {
  const offer = msg.offer;
  if (!offer || offer.items.length === 0) return null;
  const checkout = safeUrl(offer.checkout_url);
  const anyAdded = Object.values(msg.added ?? {}).some((n) => typeof n === "number" && n > 0);
  return (
    <div class="order" role="group" aria-label="Suggested items">
      <ul>
        {offer.items.map((item) => {
          const state = msg.added?.[item.sku];
          return (
            <li key={item.sku}>
              <span class="item">{item.name}</span>
              <span class="price">{formatPrice(item.price)}</span>
              <button type="button" onClick={() => onAdd(item.sku)} aria-label={`Add ${item.name} to order`}>
                {typeof state === "number" ? `Added ×${state}` : "Add to order"}
              </button>
              {state === "failed" && (
                <span class="note" role="alert">
                  Couldn't add it here.{" "}
                  {safeUrl(item.url) && <a href={safeUrl(item.url) ?? undefined}>Open the menu</a>}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {checkout && (
        <a class={`checkout${anyAdded ? "" : " quiet"}`} href={checkout}>
          Checkout
        </a>
      )}
    </div>
  );
}

function Answer({ msg }: { msg: Message }) {
  const valid = msg.final ? new Set((msg.citations ?? []).map((c) => c.n)) : null;
  const byN = new Map((msg.citations ?? []).map((c) => [c.n, c]));
  return (
    <>
      {segment(msg.text, valid).map((s, i) => {
        if (s.kind === "text") return s.text;
        if (s.kind === "link")
          return (
            <a key={i} href={s.href} target="_blank" rel="noopener noreferrer nofollow">
              {s.text}
            </a>
          );
        const c = byN.get(s.n);
        return c ? (
          <a key={i} class="cite" href={c.url} target="_blank" rel="noopener noreferrer" title={c.title}>
            [{s.n}]
          </a>
        ) : (
          <span key={i} class="cite">[{s.n}]</span>
        );
      })}
      {msg.final && msg.citations && msg.citations.length > 0 && (
        <ol class="sources" aria-label="Sources">
          {msg.citations.map((c) => (
            <li key={c.n} value={c.n}>
              <a href={c.url} target="_blank" rel="noopener noreferrer">{c.title}</a>
            </li>
          ))}
        </ol>
      )}
    </>
  );
}

export function App({ apiUrl, widgetKey }: { apiUrl: string; widgetKey: string }) {
  // The chat an earlier page of this tab left behind (see memory.ts), read once.
  const [restored] = useState(() => loadChat(widgetKey));
  // Colours seen on an earlier visit, so the launcher matches the site before any session.
  const [cachedTheme, setCachedTheme] = useState(() => loadTheme(widgetKey));
  const [open, setOpen] = useState(restored?.open ?? false);
  const [session, setSession] = useState<Session | null>(restored?.session ?? null);
  const [messages, setMessages] = useState<Message[]>(restored?.messages ?? []);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  const logRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const launcherRef = useRef<HTMLButtonElement>(null);
  const expiresAt = useRef(restored?.expiresAt ?? 0);
  // A chat reopened on a new page must not grab the keyboard focus from that page.
  const skipFocus = useRef(restored?.open === true);

  async function ensureSession(): Promise<Session> {
    if (session && Date.now() < expiresAt.current) return session;
    const s = await createSession(apiUrl, widgetKey);
    expiresAt.current = Date.now() + (s.expires_in - 30) * 1000;
    setSession(s);
    saveTheme(widgetKey, s.branding);
    return s;
  }

  // Follow the host page's light/dark mode while it changes.
  const [dark, setDark] = useState(() => hostIsDark(document));
  useEffect(() => {
    const observer = new MutationObserver(() => setDark(hostIsDark(document)));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "class"] });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!open) return;
    ensureSession()
      .then((s) => {
        setMessages((m) => (m.length ? m : [{ id: "greet", role: "bot", text: s.branding.greeting, final: true }]));
      })
      .catch(() => setError("The assistant is unavailable on this page."));
    if (skipFocus.current) skipFocus.current = false;
    else inputRef.current?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // The current look from the server (the cache above may be from an older visit).
  useEffect(() => {
    if (session) return;
    fetchBranding(apiUrl, widgetKey)
      .then((b) => {
        setCachedTheme(b);
        saveTheme(widgetKey, b);
      })
      .catch(() => undefined); // unavailable: keep the cached or default look
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Remember the chat for the next page of this tab.
  useEffect(() => {
    saveChat(widgetKey, { session, expiresAt: expiresAt.current, messages, open });
  }, [widgetKey, session, messages, open]);

  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight });
  }, [messages, status]);

  function close() {
    setOpen(false);
    launcherRef.current?.focus();
  }

  async function send(e: Event) {
    e.preventDefault();
    const text = input.trim();
    if (!text || busy) return;
    setInput("");
    setBusy(true);
    setError("");
    const botId = `b${Date.now()}`;
    setMessages((m) => [...m, { id: `u${Date.now()}`, role: "user", text }, { id: botId, role: "bot", text: "" }]);
    const update = (fn: (m: Message) => Message) =>
      setMessages((all) => all.map((m) => (m.id === botId ? fn(m) : m)));
    try {
      const s = await ensureSession();
      // The site's current cart and orders, so the bot sees the visitor's latest changes.
      const order = requestOrderSnapshot();
      for await (const ev of streamChat(apiUrl, s.session_token, text, undefined, order)) {
        if (ev.event === "token") {
          setStatus("");
          update((m) => ({ ...m, text: m.text + ev.data.text }));
        } else if (ev.event === "status") {
          setStatus(STATUS_TEXT[ev.data.tool] ?? "Working…");
        } else if (ev.event === "products") {
          const offer = ev.data;
          update((m) => ({ ...m, offer }));
        } else if (ev.event === "final") {
          // The server's sanitized answer replaces the streamed text.
          update((m) => ({ ...m, text: ev.data.text, citations: ev.data.citations, final: true, messageId: ev.data.message_id }));
        } else if (ev.event === "error") {
          update((m) => ({ ...m, text: ev.data.message, final: true }));
        }
      }
    } catch {
      update((m) => ({ ...m, text: "Sorry, something went wrong. Please try again.", final: true }));
    } finally {
      setBusy(false);
      setStatus("");
    }
  }

  function addItem(msg: Message, sku: string) {
    const item = msg.offer?.items.find((i) => i.sku === sku);
    if (!item) return;
    const ok = addToHostCart(item);
    setMessages((all) =>
      all.map((m) => {
        if (m.id !== msg.id) return m;
        const prev = m.added?.[sku];
        const next = ok ? (typeof prev === "number" ? prev + 1 : 1) : "failed";
        return { ...m, added: { ...m.added, [sku]: next } };
      }),
    );
  }

  async function rate(msg: Message, rating: 1 | -1) {
    if (!session || !msg.messageId) return;
    setMessages((all) => all.map((m) => (m.id === msg.id ? { ...m, rating } : m)));
    await sendFeedback(apiUrl, session.session_token, msg.messageId, rating).catch(() => undefined);
  }

  const branding = session?.branding ?? cachedTheme;
  const side = branding?.position === "bottom-left" ? "left" : "right";
  const style = dark ? { ...themeVars(branding), ...DARK_VARS } : themeVars(branding);
  const title = branding?.bot_name ?? "Assistant";

  return (
    <div class={`root ${side}${dark ? " dark" : ""}`} style={style as never} onKeyDown={(e) => e.key === "Escape" && open && close()}>
      {open && (
        <div class="panel" role="dialog" aria-modal="false" aria-label={title}>
          <div class="header">
            <span class="title">
              {title}
              <span class="sub">Answers from this site, with sources</span>
            </span>
            <button type="button" onClick={close} aria-label="Close chat">×</button>
          </div>
          <div class="log" ref={logRef} aria-live="polite" aria-busy={busy}>
            {messages.map((m) => (
              <div key={m.id} class={`msg ${m.role}`}>
                <span class="sr">{m.role === "user" ? "You: " : `${title}: `}</span>
                {m.role === "bot" ? <Answer msg={m} /> : m.text}
                {m.role === "bot" && m.final && <OrderCard msg={m} onAdd={(sku) => addItem(m, sku)} />}
                {m.role === "bot" && m.messageId && (
                  <div class="fb">
                    <button type="button" aria-label="Helpful" aria-pressed={m.rating === 1} onClick={() => rate(m, 1)}>👍</button>
                    <button type="button" aria-label="Not helpful" aria-pressed={m.rating === -1} onClick={() => rate(m, -1)}>👎</button>
                  </div>
                )}
              </div>
            ))}
            {status && <div class="status">{status}</div>}
            {error && <div class="status" role="alert">{error}</div>}
          </div>
          <form onSubmit={send}>
            <label class="sr" for="cb-input">Message</label>
            <textarea
              id="cb-input"
              ref={inputRef}
              value={input}
              maxLength={2000}
              placeholder="Ask a question…"
              onInput={(e) => setInput((e.target as HTMLTextAreaElement).value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) send(e);
              }}
            />
            <button type="submit" disabled={busy || !input.trim()}>Send</button>
          </form>
        </div>
      )}
      <button
        ref={launcherRef}
        class="launcher"
        type="button"
        aria-expanded={open}
        aria-label={open ? "Close chat" : `Open chat with ${title}`}
        onClick={() => (open ? close() : setOpen(true))}
      >
        {open ? <span aria-hidden="true" style={{ fontSize: "26px", lineHeight: 1 }}>×</span> : <ChatIcon />}
      </button>
    </div>
  );
}
