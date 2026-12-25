# Skills

This file lists every skill the chatbot has. A skill is a tool the model can call during a turn.

All skills are **read-only**. `SkillRegistry` refuses to load a skill whose `side_effects` is not `False`. When the bot helps with an order, it only suggests: the visitor's click changes the cart, in the browser, and the website's own checkout places the order.

| Skill | What the bot can do with it | Manifest block | Code |
| --- | --- | --- | --- |
| [`suggest_items`](#suggest_items--add-to-order-and-checkout) | Suggest products with their prices, shown on an "Add to order" card with a Checkout button | `skills.suggest_items` | [infrastructure/skills.py](infrastructure/skills.py) |
| [`view_order`](#view_order-read-the-visitors-cart-and-orders) | Read the visitor's current cart and recent orders (items, quantities, prices, totals, status) as a JSON object, so the bot sees changes the visitor just made | `skills.view_order` | [infrastructure/skills.py](infrastructure/skills.py) |
| `site_search` | Answer from the site's crawled pages, with citations; below the similarity threshold, only a catalog product the question names (and the passages mentioning it) counts | `skills.site_search` | [infrastructure/skills.py](infrastructure/skills.py) |
| `page_navigator` | Give a direct link to a curated page (menu, order, contact...) | `skills.page_navigator` | [infrastructure/skills.py](infrastructure/skills.py) |
| `handoff` | Share the ways to reach human support | `skills.handoff` | [infrastructure/skills.py](infrastructure/skills.py) |
| `account_lookup` | Phase 2: look up a signed-in customer's orders (not built yet; spec in `specs/data-provider-api.yaml`) | `skills.account_lookup` | n/a |

The model is offered tools in this order: `site_search`, `page_navigator`, `suggest_items`, `view_order`, `handoff`. That is the field order of `SkillsConfig`.

## `suggest_items`: Add to order and checkout

Flow on the demo site:

1. The visitor writes: "I'd like a Margherita and a lemonade."
2. The model calls `suggest_items(query="a Margherita and a lemonade")`. The skill searches the product catalog and returns up to `max_items` products, with name, price and the page that lists each one. The answer cites that page.
3. The bot answers, for example: "A Margherita is $17.00 and a House Lemonade is $5.00 [1]."
4. The widget shows an **Add to order** card. Each product gets a button, and below them is a **Checkout** button.
5. One click on **Add to order** fires `chatbot:add-to-cart` on `window` with `{id, name, price, qty: 1, url}`. The site adds the product to its own cart. The demo site does this in `apps/demo-site/src/store/chatbotBridge.ts`: it accepts only products on its own menu, at the menu's price, and adds them through its order store. The site calls `preventDefault()` on the event to confirm. The button then shows "Added ×n". If no site handler accepts it, the card says so and links to the product's page.
6. **Checkout** opens `checkout_url` (`/order`). There the visitor enters their name, pickup or delivery, and the time, then places the order. The website's own rules apply: hours, delivery area, minimum order, taxes.

Budgets, sections and the cheapest pick (`domain/commerce.py`):

- **Price ceilings and budgets.** `price_limit` reads "under $15", "less than 10", "moins de 12 €" or "ب ٢٠$" (Arabic-Indic digits count). With a limit, `suggest_items` keeps only products at or below it. If no product name matches, it lists the whole catalog at or below the limit, cheapest first (`ProductCatalog.priced_at_most`), and shows a spread of them on the card. `site_search` adds the same list to its result, so "what do you have under $10?" is answered from the catalog even when no page passage is close enough. A number without a currency counts only after a ceiling word, so "a pizza for 2" or "a table for 4 at 19:00" sets no limit.
- **Menu sections.** Each product keeps its section (`catalog_items.category`, from `data-category` or the nearest `<h2>` above it). Section words and their synonyms match it: "a drink" → Drinks, "an appetiser"/"starter" → Small plates, "a food"/"a meal" → pizzas, "for my kid" → Kids. Product lines read "Name (Section)".
- **Cheapest and combos.** "Cheapest", "lowest" or "minimum" sorts each part of the request by price. So "a drink, a food and an appetiser for the lowest price" offers the cheapest drink, pizza and small plate. When the model answers such a request without tools and the scope judge says STORE, the engine runs `suggest_items` along with the forced `site_search` (`wants_a_pick` in `application/conversation.py`). That way the answer uses real prices and the card appears.

What keeps it read-only:

- `side_effects = False`. The skill only reads the catalog.
- The server never sees or stores a cart.
- The model is told never to claim it added anything or placed an order.
- The card appears only when the turn's answer stands. A refused or off-topic answer shows no card.
- Prices come from the site's own markup, read when the site is crawled. A client can't make the bot quote a different price.

Where the products come from: at ingestion, `ProductIndexer` (`application/commerce.py`) runs for every indexed page. It reads product markup with `infrastructure/commerce.py`: any element with `data-name`, `data-price`, and an id in `data-sku`, `data-product-id` or `data-id`, for example the menu's `<button data-add data-id="margherita" data-name="Margherita" data-price="17.00">`. The products are stored in `catalog_items`, which has RLS like every tenant table. A product is deleted with its page.

Manifest block:

```yaml
skills:
  suggest_items:
    enabled: true
    checkout_url: "http://localhost:8080/order"   # required when enabled
    max_items: 5                                  # 1-10
```

Wire format: the chat stream has a `products` SSE event just before `final`:

```json
{"items": [{"sku": "margherita", "name": "Margherita", "price": "17.00", "url": "http://localhost:8080/menu"}], "checkout_url": "http://localhost:8080/order"}
```

To embed the widget on your own site, listen for the event:

```js
window.addEventListener("chatbot:add-to-cart", (e) => {
  const { id, name, price, qty } = e.detail;
  myCart.add(id, name, price, qty);   // use your own price list when you have one
  e.preventDefault();                 // tells the widget the item was added
});
```

## `view_order`: read the visitor's cart and orders

The website keeps its cart and placed orders in the visitor's browser, so the server can't fetch them. Instead, the site shares them with the widget, and the widget sends them along with each message:

1. Before each message, the widget fires `chatbot:get-order` on `window` (`requestOrderSnapshot` in `apps/widget/src/cart.ts`). A site that wants the bot to see its cart sets `event.detail.snapshot` in its listener. The demo site does this in `apps/demo-site/src/store/chatbotBridge.ts` (`orderSnapshot`), from its order store.
2. The widget sends the snapshot as `order` in the `POST /v1/chat` body. The limit is 20,000 characters; a larger snapshot isn't sent.
3. `SendMessage` parses it into `OrderSnapshot` (`domain/skills.py`). A malformed snapshot is dropped and logged, never an error, so a broken site cart can't break the chat. Only `id`, `name`, `price`, `qty` and the order's `number`, `placed_at`, `mode`, `when`, `status`, `cancellable`, `items`, `total` are kept. Any other field, such as a name, phone number or address, is dropped.
4. The orchestrator puts the snapshot in `SkillContext.order`. `view_order` returns it to the model as a JSON object, and cites the cart page (`cart_url`) and each order's tracking page (`track_url?n=<number>`).
5. Because the snapshot comes with every message, each answer sees the cart as it is now, including items the visitor just added or removed.

Example of what the model reads:

```json
{"source": "the visitor's browser, shared by the website for this message; the visitor can change it at any time",
 "cart": {"items": [{"id": "lemonade", "name": "House Lemonade", "qty": 2, "unit_price": "5.00", "line_total": "10.00"}],
          "item_count": 2, "subtotal_before_taxes": "10.00"},
 "orders": [{"number": "FF-48213", "mode": "pickup", "when": "asap", "status": "In the oven", "cancellable": true,
             "items": [...], "total": "19.55", "tracking_page": "[2]"}]}
```

Optional argument: `order_number`, to look at one order. When that number isn't in the snapshot, the result includes `order_not_found`.

What keeps it read-only and safe:

- `side_effects = False`. The skill reads only the snapshot sent with this message. It never calls the site and never stores the snapshot. The answer text is stored with the conversation, as usual.
- The data is the visitor's own and unverified. The JSON says so, and like every tool result it is wrapped as untrusted data, so it can't give the model instructions.
- The result is `sensitive`, so it is never cached or logged raw.
- The model is told it can't change the cart or an order. To change items it points to the order page, and to cancel it points to the tracking page.
- If the visitor clearly asks about their own cart or order and the model skips the skill, or a small model refuses by mistake, the engine calls `view_order` itself and answers from it (`asks_about_own_order` in `prompt.py`). "Add a lemonade to my cart" is still an order request, handled by `suggest_items`.
- Without a snapshot, the skill returns `NO_ORDER_DATA` and the bot says it can't see the cart from here.

Manifest block:

```yaml
skills:
  view_order:
    enabled: true
    cart_url: "http://localhost:8080/order"    # required when enabled
    track_url: "http://localhost:8080/order"   # optional; ?n=<order number> is added
```

To share your own site's cart, listen for the event:

```js
window.addEventListener("chatbot:get-order", (e) => {
  e.detail.snapshot = {
    cart: myCart.lines().map(({ id, name, price, qty }) => ({ id, name, price, qty })),
    orders: myRecentOrders().map(({ number, status, items, total }) => ({ number, status, items, total })),
  };
});
```

## Adding a skill

1. Add the implementation in `infrastructure/skills.py`. It must satisfy the `Skill` protocol in `domain/skills.py` and set `side_effects = False`. Put sources in `content` with `cite(i)` and list them in `citations`.
2. Add a config block to `SkillsConfig` in `domain/tenancy.py`. Models use `extra="forbid"`, and a skill is disabled by default unless it is harmless.
3. Register the skill in `build_services` (`infrastructure/dependency_injection.py`).
4. Add a prompt rule in `application/conversation.py` if the model needs guidance, a status text in `apps/widget/src/App.tsx` (`STATUS_TEXT`), and a row in this file.
5. Add tests under `tests/unit/skills/`, plus `tests/presentation/` if the skill changes what the API streams.
