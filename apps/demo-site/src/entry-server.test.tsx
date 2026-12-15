import { describe, expect, it } from "vitest";
import { allProducts } from "./data/menu";
import { renderAll } from "./entry-server";
import { findRoute, normalizePath } from "./routes";

// The chatbot's crawler does not run JavaScript: what it indexes is this prerendered HTML.
const pages = renderAll();
const page = (file: string) => pages.find((p) => p.file === file)!;

describe("prerendered pages", () => {
  it("writes every page, including the sitemap's", () => {
    expect(pages.map((p) => p.file)).toEqual([
      "index.html", "menu.html", "ordering.html", "hours-location.html", "allergens.html",
      "catering.html", "faq.html", "contact.html", "order.html", "track.html", "404.html",
    ]);
  });

  it("puts every product's catalog markup in the menu", () => {
    const html = page("menu.html").html;
    for (const p of allProducts()) {
      expect(html).toContain(`data-id="${p.id}"`);
      expect(html).toContain(`data-price="${p.price.toFixed(2)}"`);
    }
    expect(html.match(/data-add=""/g)).toHaveLength(allProducts().length);
  });

  it("renders the real content, not an empty shell", () => {
    expect(page("ordering.html").html).toContain("$4.49, free when the subtotal is $50.00 or more");
    expect(page("hours-location.html").html).toContain("512 Rue Saint-Joseph Est");
    expect(page("menu.html").head).toContain("<title>Menu — Fern &amp; Fire Pizzeria</title>");
  });

  it("keeps the order pages out of search and starts with an empty cart", () => {
    expect(page("order.html").head).toContain('content="noindex"');
    expect(page("order.html").html).toContain("Your order is empty.");
    expect(page("menu.html").html).toContain("<span data-cart-count=\"\">0</span>");
  });
});

describe("routes", () => {
  it("accepts the URLs nginx serves", () => {
    expect(normalizePath("/menu.html")).toBe("/menu");
    expect(normalizePath("/menu/")).toBe("/menu");
    expect(normalizePath("/index.html")).toBe("/");
    expect(findRoute("/nope").path).toBe("/404");
  });
});
