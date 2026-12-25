import { StrictMode } from "react";
import { renderToString } from "react-dom/server";
import { App } from "./App";
import { NOT_FOUND, outputFile, REDIRECTS, ROUTES, type Route } from "./routes";

const SUFFIX = " — Fern & Fire Pizzeria";

function escapeHtml(s: string): string {
  return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
}

function head(route: Route): string {
  const robots = route.noindex ? '\n<meta name="robots" content="noindex">' : "";
  return `<title>${escapeHtml(route.title)}</title>\n<meta name="description" content="${escapeHtml(route.description)}">${robots}`;
}

/** A stub for an old URL: it sends the visitor on at once (script, keeping the query string;
 * meta refresh without JavaScript) and stays out of search. */
function redirectPage(from: string, to: string): RenderedPage {
  const url = escapeHtml(to);
  const [path, hash] = to.split("#");
  const go = `location.replace(${JSON.stringify(path)}+location.search+${JSON.stringify(hash ? `#${hash}` : "")})`;
  return {
    file: outputFile(from),
    head: [
      `<title>Moved${escapeHtml(SUFFIX)}</title>`,
      '<meta name="robots" content="noindex">',
      `<link rel="canonical" href="${url}">`,
      `<meta http-equiv="refresh" content="0; url=${url}">`,
      `<script>${go}</script>`,
    ].join("\n"),
    html: `<main><p>This page has moved: <a href="${url}">continue</a>.</p></main>`,
  };
}

export interface RenderedPage {
  file: string;
  head: string;
  html: string;
}

/** Every page as static HTML, for scripts/prerender.mjs. The cart is empty here; the browser
 * fills it in after hydration. */
export function renderAll(): RenderedPage[] {
  const pages = [...ROUTES, NOT_FOUND].map((route) => ({
    file: route === NOT_FOUND ? "404.html" : outputFile(route.path),
    head: head(route),
    html: renderToString(
      <StrictMode>
        <App path={route.path} />
      </StrictMode>,
    ),
  }));
  return [...pages, ...Object.entries(REDIRECTS).map(([from, to]) => redirectPage(from, to))];
}
