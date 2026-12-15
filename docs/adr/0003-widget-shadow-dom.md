# ADR-0003: Widget isolation with Shadow DOM (iframe mode later)

Status: accepted (Phase 1) · Date: 2026-11-17

## Decision
The widget is a Preact app mounted in an open Shadow DOM under a custom element
(`<chatbot-widget-host>`), built as one IIFE file (`widget.js`, ~9 KB gzipped).
Answer text is rendered without `innerHTML`: only http(s) links become anchors, citations
become superscripts, markdown images are never rendered. The server's guardrails also
strip disallowed links and images; the widget replaces the streamed text with the
sanitized `final` text.

## Consequences
- Host CSS cannot restyle the widget (verified against a hostile stylesheet in
  `apps/widget/demo.html`), and the bundle is small.
- Shadow DOM does not isolate JavaScript; a customer with a strict CSP or untrusted
  third-party scripts should get an iframe mode (planned, not built).
