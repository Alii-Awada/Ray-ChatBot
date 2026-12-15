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

## State

`src/store/` holds all client state and logic:

| File | What it does |
| --- | --- |
| `orderStore.ts` | The store: cart, placed orders, toast. Changes only through `dispatch(action)`, which runs the pure `reducer`, saves the cart and orders to localStorage and notifies subscribers. It also syncs other tabs. |
| `useOrderStore.ts` | `useOrderStore(selector)` and `useDispatch()` for components (React's `useSyncExternalStore`). The prerender and the first render use the empty state, so hydration matches. |
| `rules.ts` | Pure rules: totals and taxes, hours and time slots, checkout validation, order progress. |
| `chatbotBridge.ts` | The widget's window events: `chatbot:add-to-cart` (menu products only, at the menu's price) and `chatbot:get-order` (cart and orders, never name, phone, address or notes). |

The data is in `src/data/`: `menu.ts` (every product, once) and `business.ts` (hours, delivery
zone, fees, taxes, cancel window). The pages in `src/pages/` state the same rules in words, and
that text is what the chatbot answers from, so change both together.

## Adding a page

Add the component in `src/pages/`, a route in `src/routes.ts` and its URL in `public/sitemap.xml`,
then rebuild and reindex (`.\chatbot.ps1 start`, then `.\chatbot.ps1 reindex`).

Keep the menu item markup (`<article>`, `<h3>`, the button's `data-id`/`data-name`/`data-price`):
ingestion reads products from it, and `src/entry-server.test.tsx` checks it.
