import { describe, expect, it } from "vitest";
import { allProducts } from "./data/menu";
import { renderAll } from "./entry-server";
import { findRoute, normalizePath, redirectTarget } from "./routes";

// The chatbot's crawler does not run JavaScript: what it indexes is this prerendered HTML.
const pages = renderAll();
const page = (file: string) => pages.find((p) => p.file === file)!;

describe("prerendered pages", () => {
  it("writes every page, including the sitemap's", () => {
    expect(pages.map((p) => p.file)).toEqual([
      "index.html", "menu.html", "info.html", "order.html", "404.html",
      // old pages, now redirect stubs
      "ordering.html", "hours-location.html", "catering.html", "faq.html", "contact.html",
      "allergens.html", "track.html",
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

  it("keeps catalog markup off the home page, so each product is indexed once", () => {
    expect(page("index.html").html).not.toContain("data-price=");
  });

  it("renders the real content, not an empty shell", () => {
    const info = page("info.html").html;
    expect(info).toContain("$4.49, free when the subtotal is $50.00 or more");
    expect(info).toContain("512 Rue Saint-Joseph Est");
    expect(info).toContain("Mobile oven");
    expect(info).toContain("Can I get half-and-half?");
    for (const id of ["hours", "delivery", "catering", "faq", "contact"]) expect(info).toContain(`id="${id}"`);
    expect(page("menu.html").html).toContain('id="allergens"');
    expect(page("menu.html").html).toContain("Gluten-free");
    expect(page("menu.html").head).toContain("<title>Menu — Fern &amp; Fire Pizzeria</title>");
  });

  it("keeps the order pages out of search and starts with an empty cart", () => {
    expect(page("order.html").head).toContain('content="noindex"');
    expect(page("order.html").html).toContain("Your order is empty.");
    expect(page("menu.html").html).toContain("<span data-cart-count=\"\">0</span>");
  });
});

describe("old pages", () => {
  it("redirect to their section, keeping the query string", () => {
    const stub = page("track.html");
    expect(stub.head).toContain('content="noindex"');
    expect(stub.head).toContain('http-equiv="refresh" content="0; url=/order#track"');
    expect(stub.head).toContain('location.replace("/order"+location.search+"#track")');
    expect(redirectTarget("/track", "?n=FF-12345")).toBe("/order?n=FF-12345#track");
    expect(redirectTarget("/hours-location.html")).toBe("/info#hours");
    expect(redirectTarget("/menu")).toBeNull();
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
