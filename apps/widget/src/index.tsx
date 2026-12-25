// Entry point. Usage on a customer page:
//   <script src="https://cdn.example.com/v1/widget.js"
//           data-widget-key="pk_..." data-api-url="https://api.example.com" defer></script>
// data-api-url may be relative ("/" = the page's own origin, when the site forwards /v1/).
import { render } from "preact";
import { resolveApiUrl } from "./api";
import { App } from "./App";
import { startFresh } from "./memory";
import { styles } from "./styles";

function mount(script: HTMLScriptElement | null): void {
  const widgetKey = script?.dataset.widgetKey;
  const apiUrl = resolveApiUrl(script?.dataset.apiUrl, document.baseURI);
  if (!widgetKey || !apiUrl) {
    console.warn("[chatbot] data-widget-key and data-api-url are required");
    return;
  }
  if (document.querySelector("chatbot-widget-host")) return; // already mounted
  const host = document.createElement("chatbot-widget-host");
  const shadow = host.attachShadow({ mode: "open" });
  const style = document.createElement("style");
  style.textContent = styles;
  shadow.appendChild(style);
  const container = document.createElement("div");
  shadow.appendChild(container);
  document.body.appendChild(host);
  startFresh(widgetKey); // a refresh starts a new chat; moving between pages keeps it
  render(<App apiUrl={apiUrl} widgetKey={widgetKey} />, container);
}

// currentScript is null for module scripts (dev mode), so fall back to a data-attribute lookup.
const current =
  (document.currentScript as HTMLScriptElement | null) ??
  document.querySelector<HTMLScriptElement>("script[data-widget-key]");
if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => mount(current));
} else {
  mount(current);
}
