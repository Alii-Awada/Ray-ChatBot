import { describe, expect, it } from "vitest";
import type { Session } from "./api";
import {
  type ChatMemory,
  type ChatMessage,
  INTERRUPTED_TEXT,
  MAX_MESSAGES,
  clearChat,
  loadChat,
  saveChat,
  startFresh,
} from "./memory";

/** In-memory stand-in for sessionStorage. */
class FakeStorage {
  items = new Map<string, string>();
  getItem(k: string) {
    return this.items.get(k) ?? null;
  }
  setItem(k: string, v: string) {
    this.items.set(k, v);
  }
  removeItem(k: string) {
    this.items.delete(k);
  }
}

const KEY = "pk_demo_store_0123456789abcdef";
const NOW = 1_000_000;
const SESSION: Session = {
  session_token: "tok",
  expires_in: 1800,
  conversation_id: "c1",
  branding: { bot_name: "Bot", primary_color: "#000000", position: "bottom-right", greeting: "Hi" },
  languages: ["en"],
};
const CHAT: ChatMessage[] = [
  { id: "u1", role: "user", text: "Do you have pancakes?" },
  { id: "b1", role: "bot", text: "Yes [1].", final: true, messageId: "m1", citations: [{ n: 1, title: "Menu", url: "http://x/menu" }] },
];
const memory = (over: Partial<ChatMemory> = {}): ChatMemory => ({
  session: SESSION,
  expiresAt: NOW + 60_000,
  messages: CHAT,
  open: true,
  ...over,
});

describe("chat memory", () => {
  it("brings the chat back on the next page of the tab", () => {
    const store = new FakeStorage();
    saveChat(KEY, memory(), store);
    expect(loadChat(KEY, NOW, store)).toEqual(memory());
  });

  it("is forgotten on a refresh but kept on other navigations", () => {
    const store = new FakeStorage();
    saveChat(KEY, memory(), store);
    startFresh(KEY, false, store);
    expect(loadChat(KEY, NOW, store)).not.toBeNull();
    startFresh(KEY, true, store);
    expect(loadChat(KEY, NOW, store)).toBeNull();
  });

  it("keeps the messages but drops an expired session", () => {
    const store = new FakeStorage();
    saveChat(KEY, memory({ expiresAt: NOW - 1 }), store);
    const back = loadChat(KEY, NOW, store);
    expect(back?.session).toBeNull();
    expect(back?.expiresAt).toBe(0);
    expect(back?.messages).toEqual(CHAT);
  });

  it("replaces a reply cut off by leaving the page with a note", () => {
    const store = new FakeStorage();
    const cut: ChatMessage = { id: "b2", role: "bot", text: "Half an unsanitized ans" };
    saveChat(KEY, memory({ messages: [...CHAT, cut] }), store);
    const restoredMessages = loadChat(KEY, NOW, store)?.messages ?? [];
    expect(restoredMessages[restoredMessages.length - 1]).toEqual({
      id: "b2",
      role: "bot",
      text: INTERRUPTED_TEXT,
      final: true,
    });
  });

  it("keeps only the latest messages", () => {
    const store = new FakeStorage();
    const many = Array.from({ length: MAX_MESSAGES + 5 }, (_, i): ChatMessage => ({ id: `u${i}`, role: "user", text: `q${i}` }));
    saveChat(KEY, memory({ messages: many }), store);
    const back = loadChat(KEY, NOW, store)?.messages ?? [];
    expect(back).toHaveLength(MAX_MESSAGES);
    expect(back[0].id).toBe("u5");
  });

  it("is separate per widget and can be cleared", () => {
    const store = new FakeStorage();
    saveChat(KEY, memory(), store);
    expect(loadChat("pk_other_widget_000000", NOW, store)).toBeNull();
    clearChat(KEY, store);
    expect(loadChat(KEY, NOW, store)).toBeNull();
  });

  it("ignores corrupt data and blocked storage", () => {
    const store = new FakeStorage();
    store.setItem(`chatbot:${KEY}`, "{not json");
    expect(loadChat(KEY, NOW, store)).toBeNull();
    store.setItem(`chatbot:${KEY}`, JSON.stringify({ messages: "nope" }));
    expect(loadChat(KEY, NOW, store)).toBeNull();

    const blocked = {
      getItem: () => {
        throw new Error("SecurityError");
      },
      setItem: () => {
        throw new Error("QuotaExceededError");
      },
      removeItem: () => {
        throw new Error("SecurityError");
      },
    };
    expect(() => saveChat(KEY, memory(), blocked)).not.toThrow();
    expect(() => startFresh(KEY, true, blocked)).not.toThrow();
    expect(loadChat(KEY, NOW, blocked)).toBeNull();
    expect(loadChat(KEY, NOW, null)).toBeNull();
  });
});
