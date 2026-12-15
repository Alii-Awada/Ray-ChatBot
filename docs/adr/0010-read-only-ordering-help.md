# ADR-0010: Ordering help stays read-only: suggest, the visitor clicks, the site checks out

Status: accepted · Date: 2026-12-09 · Keeps: ADR-0007, ADR-0008, the read-only skill rule

## Context
Visitors want to order through the chat ("two pancakes and a latte"). One option was to
let skills change state, with a server-side cart and an order placed by the bot. That
would end the platform's main safety property: a skill never acts, and the registry
enforces this in code. It would also put the cart in two places, the server and the
site's own cart in the browser, which is the one the site's checkout reads.

## Decision
- The registry still refuses any skill with `side_effects != False`.
- New read-only skill `suggest_items`: it searches a per-tenant **product catalog** and
  returns products (`SkillResult.products`, `ProductOffer`) with prices and their page,
  which the answer cites.
- The catalog is built while crawling. A `PageObserver` hook in `IngestionPipeline`
  (`domain.knowledge.documents`) passes every indexed page to `ProductIndexer`, a new
  `commerce` context. `ProductIndexer` reads the product markup (`data-name`,
  `data-price`, `data-sku`/`data-product-id`/`data-id`) and replaces the page's rows in
  `catalog_items`. That table has RLS and is in `TENANT_TABLES`; a foreign key deletes
  a page's products when the page is pruned.
- The orchestrator collects the turn's offers. When the answer stands, it emits one
  `products` event before `final`. `SendMessage` adds the manifest's `checkout_url`, and
  SSE sends `products {items, checkout_url}`. A refused or off-topic turn offers nothing.
- The widget shows an "Add to order" card. A click fires the cancelable `window` event
  `chatbot:add-to-cart`. The site adds the product to its own cart and calls
  `preventDefault()` to confirm. "Checkout" opens `checkout_url`, where the visitor
  enters name, pickup or delivery, and time, and places the order.
- Manifest block `skills.suggest_items {enabled, checkout_url, max_items}`. It is off
  by default, `checkout_url` is required when enabled, and its host is an allowed link host.

## Consequences
- Nothing changes without the visitor's click, and then only in the visitor's browser. The
  server has no cart state, so it adds no new tenant-isolation risk beyond the catalog
  table, which the RLS tests cover.
- Prices shown come from the site's markup as of the last crawl. The site's checkout
  stays authoritative; the demo site re-prices from its own menu when it can.
- Offers are not stored with the message, so a reloaded history shows the text without the card.
- Sites need product markup, or a future extractor such as JSON-LD `Product`, for
  `suggest_items` to find anything.
