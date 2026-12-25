/** Every page of the site: its path, its <head> and its component. The prerender script writes
 * one HTML file per route (``/`` → index.html, ``/menu`` → menu.html). A new page also needs a
 * line in public/sitemap.xml so the chatbot indexes it (the order page is not indexed).
 *
 * The site used to have one page per topic; those URLs (``REDIRECTS``) now land on a section of
 * a merged page, so old links and bookmarks keep working. */

import type { ComponentType } from "react";
import { HomePage } from "./pages/Home";
import { InfoPage } from "./pages/Info";
import { MenuPage } from "./pages/Menu";
import { NotFoundPage } from "./pages/NotFound";
import { OrderPage } from "./pages/Order";

export interface Route {
  path: string;
  title: string;
  description: string;
  noindex?: boolean;
  Page: ComponentType;
}

const SUFFIX = " — Fern & Fire Pizzeria";

export const ROUTES: Route[] = [
  {
    path: "/",
    title: "Fern & Fire Pizzeria — Wood-fired pizza in Québec City",
    description: "Neapolitan-style wood-fired pizza in Saint-Roch, Québec City. Order online for pickup or delivery.",
    Page: HomePage,
  },
  {
    path: "/menu",
    title: "Menu" + SUFFIX,
    description:
      "Full menu with prices: red and white wood-fired pizzas, small plates, salads, desserts and drinks; allergens and dietary needs.",
    Page: MenuPage,
  },
  {
    path: "/info",
    title: "Visit & info" + SUFFIX,
    description:
      "Hours and location, pickup and delivery, payment and refunds, events and catering, FAQ and contact.",
    Page: InfoPage,
  },
  {
    path: "/order",
    title: "Your order" + SUFFIX,
    description: "Review your order, choose pickup or delivery, and track it.",
    noindex: true,
    Page: OrderPage,
  },
];

export const NOT_FOUND: Route = {
  path: "/404",
  title: "Page not found" + SUFFIX,
  description: "This page does not exist.",
  noindex: true,
  Page: NotFoundPage,
};

/** Old page → where its content lives now. The query string is kept (``/track?n=FF-12345``). */
export const REDIRECTS: Record<string, string> = {
  "/ordering": "/info#delivery",
  "/hours-location": "/info#hours",
  "/catering": "/info#catering",
  "/faq": "/info#faq",
  "/contact": "/info#contact",
  "/allergens": "/menu#allergens",
  "/track": "/order#track",
};

/** "/menu", "/menu/", "/menu.html" and "/index.html" all name a route. */
export function normalizePath(pathname: string): string {
  let p = pathname.replace(/\.html$/, "").replace(/\/index$/, "/");
  if (p.length > 1) p = p.replace(/\/+$/, "");
  return p || "/";
}

export function findRoute(pathname: string): Route {
  const p = normalizePath(pathname);
  return ROUTES.find((r) => r.path === p) ?? NOT_FOUND;
}

/** Where an old URL now points (with its query string), or null for a current page. */
export function redirectTarget(pathname: string, search = ""): string | null {
  const target = REDIRECTS[normalizePath(pathname)];
  if (!target) return null;
  const [path, hash] = target.split("#");
  return `${path}${search}${hash ? `#${hash}` : ""}`;
}

export function outputFile(path: string): string {
  return path === "/" ? "index.html" : `${path.slice(1)}.html`;
}
