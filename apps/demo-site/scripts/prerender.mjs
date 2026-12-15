// Writes one static HTML file per page into dist/, from the browser build's dist/index.html
// template and the server build in dist-ssr/. Crawlers (including the chatbot's ingestion, which
// does not run JavaScript) read the full page; in the browser React hydrates it.
import { readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const dist = join(root, "dist");
const ssr = join(root, "dist-ssr");

const template = readFileSync(join(dist, "index.html"), "utf8");
const { renderAll } = await import(pathToFileURL(join(ssr, "entry-server.js")).href);

for (const page of renderAll()) {
  const html = template.replace("<!--app-head-->", page.head).replace("<!--app-html-->", page.html);
  if (html.includes("<!--app-")) throw new Error(`template placeholder left in ${page.file}`);
  writeFileSync(join(dist, page.file), html);
  console.log(`prerendered ${page.file}`);
}
rmSync(ssr, { recursive: true, force: true });
