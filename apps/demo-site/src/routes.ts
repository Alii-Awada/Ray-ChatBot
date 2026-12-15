/** Every page of the site: its path, its <head> and its component. The prerender script writes
 * one HTML file per route (``/`` → index.html, ``/menu`` → menu.html). A new page also needs a
 * line in public/sitemap.xml so the chatbot indexes it (order and track are not indexed). */

import type { ComponentType } from "react";
import { AllergensPage } from "./pages/Allergens";
import { CateringPage } from "./pages/Catering";
import { ContactPage } from "./pages/Contact";
import { FaqPage } from "./pages/Faq";
import { HomePage } from "./pages/Home";
import { HoursPage } from "./pages/Hours";
import { MenuPage } from "./pages/Menu";
import { NotFoundPage } from "./pages/NotFound";
import { OrderPage } from "./pages/Order";
import { OrderingPage } from "./pages/Ordering";
import { TrackPage } from "./pages/Track";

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
    description: "Full menu with prices: red and white wood-fired pizzas, small plates, salads, desserts and drinks.",
    Page: MenuPage,
  },
  {
    path: "/ordering",
    title: "Pickup & delivery" + SUFFIX,
    description: "Online ordering hours, delivery area, fees, minimum, payment, taxes, tips, cancellations and refunds.",
    Page: OrderingPage,
  },
  {
    path: "/hours-location",
    title: "Hours & location" + SUFFIX,
    description: "Opening hours, address, parking, transit, reservations and accessibility.",
    Page: HoursPage,
  },
  {
    path: "/allergens",
    title: "Allergens & dietary needs" + SUFFIX,
    description: "Allergens, gluten-free crust, vegan and vegetarian options, nuts and substitutions.",
    Page: AllergensPage,
  },
  {
    path: "/catering",
    title: "Events & catering" + SUFFIX,
    description: "Pizza party trays, mobile wood-fired oven and private room for groups.",
    Page: CateringPage,
  },
  { path: "/faq", title: "FAQ" + SUFFIX, description: "Answers to common questions about Fern & Fire.", Page: FaqPage },
  { path: "/contact", title: "Contact" + SUFFIX, description: "Phone, email and address of Fern & Fire Pizzeria.", Page: ContactPage },
  {
    path: "/order",
    title: "Your order" + SUFFIX,
    description: "Review your order and choose pickup or delivery.",
    noindex: true,
    Page: OrderPage,
  },
  {
    path: "/track",
    title: "Track your order" + SUFFIX,
    description: "Follow the status of an online order.",
    noindex: true,
    Page: TrackPage,
  },
];

export const NOT_FOUND: Route = {
  path: "/404",
  title: "Page not found" + SUFFIX,
  description: "This page does not exist.",
  noindex: true,
  Page: NotFoundPage,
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

export function outputFile(route: Route): string {
  return route.path === "/" ? "index.html" : `${route.path.slice(1)}.html`;
}
