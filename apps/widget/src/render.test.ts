import { describe, expect, it } from "vitest";
import { parseSse } from "./api";
import { segment } from "./render";

describe("segment", () => {
  it("splits text, links and citations", () => {
    const segs = segment("See [returns](https://a.com/r) or https://a.com/x. Done [1][7]", new Set([1]));
    expect(segs).toEqual([
      { kind: "text", text: "See " },
      { kind: "link", text: "returns", href: "https://a.com/r" },
      { kind: "text", text: " or " },
      { kind: "link", text: "https://a.com/x", href: "https://a.com/x" },
      { kind: "text", text: "." },
      { kind: "text", text: " Done " },
      { kind: "cite", n: 1 },
    ]);
  });

  it("never turns javascript: URLs into links", () => {
    const segs = segment("[x](javascript:alert(1))", null);
    expect(segs.every((s) => s.kind !== "link")).toBe(true);
  });
});

describe("parseSse", () => {
  it("parses events split across chunks", async () => {
    const enc = new TextEncoder();
    const parts = ['event: token\ndata: {"text":"He', 'llo"}\n\nevent: final\ndata: {"text":"Hello"}\n\n'];
    const stream = new ReadableStream<Uint8Array>({
      start(c) {
        parts.forEach((p) => c.enqueue(enc.encode(p)));
        c.close();
      },
    });
    const events = [];
    for await (const e of parseSse(stream)) events.push(e);
    expect(events).toEqual([
      { event: "token", data: { text: "Hello" } },
      { event: "final", data: { text: "Hello" } },
    ]);
  });
});
