// Turns answer text into safe segments. Never uses innerHTML: links become anchors only
// for http(s) URLs, citations become superscript references, everything else is text.

export type Segment =
  | { kind: "text"; text: string }
  | { kind: "link"; text: string; href: string }
  | { kind: "cite"; n: number };

const TOKEN_RE = /\[([^\]\n]{1,200})\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>()[\]]+)|\[(\d{1,3})\]/g;

export function segment(text: string, validCitations: Set<number> | null): Segment[] {
  const out: Segment[] = [];
  let last = 0;
  for (const m of text.matchAll(TOKEN_RE)) {
    const start = m.index ?? 0;
    if (start > last) out.push({ kind: "text", text: text.slice(last, start) });
    if (m[2]) {
      out.push({ kind: "link", text: m[1], href: m[2] });
    } else if (m[3]) {
      const url = m[3].replace(/[.,;:!?'"]+$/, "");
      out.push({ kind: "link", text: url, href: url });
      if (url.length < m[3].length) out.push({ kind: "text", text: m[3].slice(url.length) });
    } else if (m[4]) {
      const n = Number(m[4]);
      // While streaming (null) show citations optimistically; after "final", only valid ones.
      if (validCitations === null || validCitations.has(n)) out.push({ kind: "cite", n });
    }
    last = start + m[0].length;
  }
  if (last < text.length) out.push({ kind: "text", text: text.slice(last) });
  return out;
}
