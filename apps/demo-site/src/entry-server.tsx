import { StrictMode } from "react";
import { renderToString } from "react-dom/server";
import { App } from "./App";
import { NOT_FOUND, outputFile, ROUTES, type Route } from "./routes";

function escapeHtml(s: string): string {
  return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
}

function head(route: Route): string {
  const robots = route.noindex ? '\n<meta name="robots" content="noindex">' : "";
  return `<title>${escapeHtml(route.title)}</title>\n<meta name="description" content="${escapeHtml(route.description)}">${robots}`;
}

export interface RenderedPage {
  file: string;
  head: string;
  html: string;
}

/** Every page as static HTML, for scripts/prerender.mjs. The cart is empty here; the browser
 * fills it in after hydration. */
export function renderAll(): RenderedPage[] {
  return [...ROUTES, NOT_FOUND].map((route) => ({
    file: route === NOT_FOUND ? "404.html" : outputFile(route),
    head: head(route),
    html: renderToString(
      <StrictMode>
        <App path={route.path} />
      </StrictMode>,
    ),
  }));
}
