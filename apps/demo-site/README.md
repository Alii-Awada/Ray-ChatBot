# Demo website: Fern & Fire Pizzeria

The fictional "customer site" the chatbot is tested on. React 19 + TypeScript + Vite.

```bash
npm ci
npm test         # store, rules, chatbot bridge and prerendered pages (Vitest)
npm run build    # typecheck, browser bundle, then one static HTML file per page in dist/
npm run dev      # http://localhost:5173, rendered in the browser only
```

## Why prerendered

The chatbot's ingestion crawls `http://localhost:8080/sitemap.xml` and reads HTML without running
JavaScript. So `npm run build` renders every route in `src/routes.ts` to `dist/<page>.html`
(`scripts/prerender.mjs` with the server build of `src/entry-server.tsx`), and React hydrates the
page in the browser. Links are plain `<a>` tags, so each page is a full load. nginx
(`nginx.conf` in this folder) and `infra/native/serve_site.py` serve `dist/`.

## Pages and look

Four pages: Home (`/`), Menu (`/menu`, with the allergens section), Visit & info (`/info`: hours,
pickup and delivery, catering, FAQ, contact) and Your order (`/order`: cart, details, tracking).
The topic sections live in `src/sections/` and keep the full text the chatbot answers from. The
old one-topic URLs (`/ordering`, `/hours-location`, `/allergens`, `/catering`, `/faq`,
`/contact`, `/track`) are prerendered as noindex redirect stubs to their section (`REDIRECTS` in
`src/routes.ts`), so old links and bookmarks still work.

Light and dark mode: every colour is a CSS variable in `src/site.css`, with dark values under
`[data-theme="dark"]`. An inline script in `index.html` sets `data-theme` before the first paint
(the saved choice in localStorage `ff-theme`, else the system setting), and the header's toggle
switches it. The chat widget watches that attribute and switches to its dark palette too.
Headings use Fraunces and body text Inter (Google Fonts, with system fallbacks).

## State

`src/store/` holds all client state and logic:

| File | What it does |
| --- | --- |
| `orderStore.ts` | The store: cart, placed orders, toast. Changes only through `dispatch(action)`, which runs the pure `reducer`, saves the cart and orders to localStorage and notifies subscribers. It also syncs other tabs. |
| `useOrderStore.ts` | `useOrderStore(selector)` and `useDispatch()` for components (React's `useSyncExternalStore`). The prerender and the first render use the empty state, so hydration matches. |
| `rules.ts` | Pure rules: totals and taxes, hours and time slots, checkout validation, order progress. |
| `chatbotBridge.ts` | The widget's window events: `chatbot:add-to-cart` (menu products only, at the menu's price) and `chatbot:get-order` (cart and orders, never name, phone, address or notes). |

The data is in `src/data/`: `menu.ts` (every product, once) and `business.ts` (hours, delivery
zone, fees, taxes, cancel window). The sections in `src/sections/` state the same rules in words, and
that text is what the chatbot answers from, so change both together.

## Adding a page

Add the component in `src/pages/`, a route in `src/routes.ts` and its URL in `public/sitemap.xml`,
then rebuild and reindex (`.\chatbot.ps1 start`, then `.\chatbot.ps1 reindex`).

Keep the menu item markup (`<article>`, `<h3>`, the button's `data-id`/`data-name`/`data-price`):
ingestion reads products from it, and `src/entry-server.test.tsx` checks it.
