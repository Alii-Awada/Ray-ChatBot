"""HTML cleaning: drop chrome (nav, footer, cookie banners), keep headings and tables."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup, Tag

from domain.knowledge.chunking import Section
from domain.knowledge.documents import CleanDocument

_DROP_TAGS = [
    "script",
    "style",
    "noscript",
    "nav",
    "footer",
    "aside",
    "form",
    "iframe",
    "svg",
    "button",
    "template",
]
_CHROME_RE = re.compile(
    r"cookie|consent|gdpr|banner|newsletter|popup|modal|breadcrumb|skip-link|share|social",
    re.I,
)
_HEADINGS = ("h1", "h2", "h3")
_BLOCKS = ("p", "li", "td", "th", "pre", "blockquote", "dd", "dt", "h4", "h5", "h6")


def _is_chrome(tag: Tag) -> bool:
    attrs = " ".join(
        [str(tag.get("id") or ""), " ".join(tag.get("class") or []), str(tag.get("role") or "")]
    )
    return bool(_CHROME_RE.search(attrs)) or tag.get("aria-hidden") == "true"


def _table_text(table: Tag) -> str:
    rows = []
    for tr in table.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
        if any(cells):
            rows.append(" | ".join(cells))
    return "\n".join(rows)


def clean_html(html: str, url: str, default_language: str = "en") -> CleanDocument:
    soup = BeautifulSoup(html, "html.parser")

    canonical = soup.find("link", rel="canonical")
    if isinstance(canonical, Tag) and str(canonical.get("href", "")).startswith("http"):
        url = str(canonical["href"])
    html_tag = soup.find("html")
    lang = default_language
    if isinstance(html_tag, Tag) and html_tag.get("lang"):
        lang = str(html_tag["lang"]).split("-")[0].lower()[:5]
    title = soup.title.get_text(strip=True) if soup.title else ""

    for tag in soup.find_all(_DROP_TAGS):
        tag.decompose()
    for tag in soup.find_all("header"):  # site header, but keep article headers
        if tag.find_parent(["main", "article"]) is None:
            tag.decompose()
    for tag in soup.find_all(True):
        if isinstance(tag, Tag) and not tag.decomposed and _is_chrome(tag):
            tag.decompose()

    root = soup.find("main") or soup.find("article") or soup.body or soup
    sections: list[Section] = []
    path: list[str] = []
    buf: list[str] = []

    def flush() -> None:
        text = "\n\n".join(b for b in buf if b).strip()
        if text:
            sections.append(Section(tuple(path), text))
        buf.clear()

    for el in root.find_all([*_HEADINGS, *_BLOCKS, "table"]):
        if not isinstance(el, Tag):
            continue
        # skip blocks nested in a table (the table is emitted whole) or in another block
        if el.name != "table" and el.find_parent("table") is not None:
            continue
        if el.name in _BLOCKS and el.find_parent(list(_BLOCKS)) is not None:
            continue
        if el.name in _HEADINGS:
            flush()
            level = int(el.name[1])
            heading = el.get_text(" ", strip=True)
            path[:] = [*path[: level - 1], heading]
            continue
        text = _table_text(el) if el.name == "table" else el.get_text(" ", strip=True)
        if el.name == "li" and text:
            text = f"- {text}"
        if text:
            buf.append(text)
    flush()
    if not sections:  # div-soup pages with no semantic blocks: fall back to plain text
        lines = [ln.strip() for ln in root.get_text("\n").splitlines() if ln.strip()]
        if lines:
            sections.append(Section((), "\n".join(lines)))

    if not title and sections and sections[0].heading_path:
        title = sections[0].heading_path[0]
    return CleanDocument(url=url, title=title, language=lang, sections=sections)
