import { StrictMode } from "react";
import { createRoot, hydrateRoot } from "react-dom/client";
import { App } from "./App";
import { findRoute, redirectTarget } from "./routes";
import { installChatbotBridge } from "./store/chatbotBridge";
import { orderStore, syncAcrossTabs } from "./store/orderStore";
import "./site.css";

// Listen before the widget (loaded after this module) can fire its first event.
installChatbotBridge(orderStore, window);
syncAcrossTabs(orderStore, window);

// An old page URL: its prerendered stub already redirects; this covers `npm run dev`.
const moved = redirectTarget(location.pathname, location.search);
if (moved) location.replace(moved);
else start();

function start() {
  const container = document.getElementById("root")!;
  const app = (
    <StrictMode>
      <App path={location.pathname} />
    </StrictMode>
  );
  if (container.hasChildNodes()) {
    hydrateRoot(container, app); // prerendered page (production build)
  } else {
    document.title = findRoute(location.pathname).title; // `npm run dev`: no prerendering
    createRoot(container).render(app);
  }
}
