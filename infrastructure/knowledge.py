"""Crawler, HTML cleaner and the pgvector chunk store.

Sections:

- crawler: URL discovery (sitemaps, seed lists) and polite fetching with robots.txt support.
- html_cleaner: HTML cleaning: drop chrome (nav, footer, cookie banners), keep headings and tables.
- pg_chunk_store: pgvector chunk store: implements ChunkRepository (cosine + full-text, fused with
  RRF).
"""

from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser
from uuid import UUID

import httpx
import numpy as np
from bs4 import BeautifulSoup, Tag

from domain.knowledge import (
    Chunk,
    CleanDocument,
    FetchedPage,
    RetrievedChunk,
    Section,
    on_allowed_host,
)
from domain.tenancy import SiteSource
from infrastructure.shared import Database

# ---- crawler -----------------------------------------------------------------------------------
# Phase 1 fetches with plain HTTP only. The headless-browser fallback for JS-rendered
# pages (Playwright) is a Phase 2 item.

logger = logging.getLogger("ingestion.crawl")

USER_AGENT = "ChatbotPlatformIndexer/0.1 (+https://example.invalid/bot)"
_SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
MAX_SITEMAP_DEPTH = 3
MAX_PAGE_BYTES = 5 * 1024 * 1024


def _parse_sitemap(xml_text: str) -> tuple[list[str], list[str]]:
    """Returns (page_urls, child_sitemap_urls). Uses stdlib ET with no external entities."""
    if "<!DOCTYPE" in xml_text[:2000] or "<!ENTITY" in xml_text[:5000]:
        raise ValueError("sitemap with DTD/entities refused")
    root = ET.fromstring(xml_text)  # noqa: S314 - DTDs rejected above
    pages = [el.text.strip() for el in root.iter(f"{_SITEMAP_NS}loc") if el.text]
    if root.tag == f"{_SITEMAP_NS}sitemapindex":
        return [], pages
    return pages, []


def filter_urls(urls: Iterable[str], source: SiteSource, allowed_hosts: set[str]) -> list[str]:
    include = [re.compile(p) for p in source.include]
    exclude = [re.compile(p) for p in source.exclude]
    seen: set[str] = set()
    out: list[str] = []
    for url in urls:
        url = url.split("#", 1)[0]
        if not on_allowed_host(url, allowed_hosts):
            continue
        if include and not any(p.search(url) for p in include):
            continue
        if any(p.search(url) for p in exclude):
            continue
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


class Crawler:
    def __init__(
        self,
        *,
        concurrency: int = 4,
        timeout_s: float = 20.0,
        max_pages: int = 2000,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT},
            timeout=timeout_s,
            follow_redirects=True,
            transport=transport,
        )
        self._sem = asyncio.Semaphore(concurrency)
        self._max_pages = max_pages
        self._robots: dict[str, RobotFileParser] = {}

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _robots_for(self, url: str) -> RobotFileParser:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        if base not in self._robots:
            parser = RobotFileParser()
            try:
                resp = await self._client.get(f"{base}/robots.txt")
                parser.parse(resp.text.splitlines() if resp.status_code == 200 else [])
            except httpx.HTTPError:
                parser.parse([])
            self._robots[base] = parser
        return self._robots[base]

    async def allowed_by_robots(self, url: str) -> bool:
        return (await self._robots_for(url)).can_fetch(USER_AGENT, url)

    async def discover(self, source: SiteSource, allowed_hosts: set[str]) -> list[str]:
        if source.type == "urls":
            urls = [str(u) for u in source.urls]
        elif source.type == "sitemap":
            assert source.url is not None
            urls = await self._walk_sitemap(str(source.url), depth=0)
        else:  # uploads are handled by the admin console (Phase 2)
            return []
        urls = filter_urls(urls, source, allowed_hosts)
        allowed = [u for u in urls if await self.allowed_by_robots(u)]
        if len(allowed) > self._max_pages:
            logger.warning("crawl_truncated", extra={"found": len(allowed), "max": self._max_pages})
        return allowed[: self._max_pages]

    async def _walk_sitemap(self, url: str, depth: int) -> list[str]:
        if depth > MAX_SITEMAP_DEPTH:
            return []
        try:
            resp = await self._client.get(url)
            resp.raise_for_status()
            pages, children = _parse_sitemap(resp.text)
        except (httpx.HTTPError, ET.ParseError, ValueError) as exc:
            logger.warning("sitemap_failed", extra={"url": url, "error": str(exc)})
            return []
        for child in children:
            pages.extend(await self._walk_sitemap(urljoin(url, child), depth + 1))
        return pages

    async def fetch(self, url: str) -> FetchedPage | None:
        async with self._sem:
            try:
                resp = await self._client.get(url)
            except httpx.HTTPError as exc:
                logger.warning("fetch_failed", extra={"url": url, "error": str(exc)})
                return None
        ctype = resp.headers.get("content-type", "")
        if resp.status_code != 200 or "html" not in ctype:
            logger.info(
                "fetch_skipped", extra={"url": url, "status": resp.status_code, "ctype": ctype}
            )
            return None
        if len(resp.content) > MAX_PAGE_BYTES:
            logger.warning("page_too_large", extra={"url": url})
            return None
        return FetchedPage(url=str(resp.url), html=resp.text)


# ---- html_cleaner ------------------------------------------------------------------------------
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


# ---- pg_chunk_store ----------------------------------------------------------------------------
RRF_K = 60


# Keyword side: plainto_tsquery gives an AND query; we turn it into OR so natural
# questions still match, and let ts_rank_cd reward chunks matching more terms.
_HYBRID_SQL = """
WITH q AS (
    SELECT NULLIF(replace(plainto_tsquery('simple', $3)::text, '&', '|'), '')::tsquery AS tsq
),
vec AS (
    SELECT c.id, 1 - (c.embedding <=> $1) AS sim,
           row_number() OVER (ORDER BY c.embedding <=> $1) AS rnk
    FROM chunks c
    WHERE c.tenant_id = $2
    ORDER BY c.embedding <=> $1
    LIMIT $4
),
kw AS (
    SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.tsv, q.tsq) DESC) AS rnk
    FROM chunks c, q
    WHERE c.tenant_id = $2 AND q.tsq IS NOT NULL AND c.tsv @@ q.tsq
    ORDER BY ts_rank_cd(c.tsv, q.tsq) DESC
    LIMIT $4
),
ids AS (SELECT id FROM vec UNION SELECT id FROM kw)
SELECT c.id, c.url, c.title, c.section_path, c.content,
       COALESCE(vec.sim, 0)::float8 AS sim,
       (COALESCE(1.0 / ($6 + vec.rnk), 0) + COALESCE(1.0 / ($6 + kw.rnk), 0))::float8 AS score
FROM ids
JOIN chunks c ON c.id = ids.id
LEFT JOIN vec ON vec.id = ids.id
LEFT JOIN kw ON kw.id = ids.id
WHERE c.tenant_id = $2
ORDER BY score DESC
LIMIT $5
"""


class ChunkStore:
    """Tenant-scoped reads and writes.

    Isolation is enforced twice: RLS via ``Database.tenant_tx`` and an explicit
    ``tenant_id = $n`` predicate on every query.
    """

    def __init__(self, db: Database) -> None:
        self._db = db

    async def existing_hashes(self, tenant_id: str, url: str) -> dict[int, str]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                "SELECT chunk_index, content_hash FROM chunks WHERE tenant_id = $1 AND url = $2",
                tenant_id,
                url,
            )
        return {r["chunk_index"]: r["content_hash"] for r in rows}

    async def upsert_document(
        self,
        tenant_id: str,
        *,
        url: str,
        title: str,
        language: str,
        doc_hash: str,
        chunks: Sequence[Chunk],
        embeddings: Sequence[Sequence[float] | None],
        embedding_model: str,
    ) -> int:
        """Replace a document's chunks; ``None`` embeddings mean "unchanged, keep".

        Returns the number of chunks written.
        """
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings length mismatch")
        async with self._db.tenant_tx(tenant_id) as conn:
            doc_id: UUID = await conn.fetchval(
                """
                INSERT INTO documents (tenant_id, url, title, language, content_hash)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (tenant_id, url) DO UPDATE
                   SET title = EXCLUDED.title, language = EXCLUDED.language,
                       content_hash = EXCLUDED.content_hash, fetched_at = now()
                RETURNING id
                """,
                tenant_id,
                url,
                title,
                language,
                doc_hash,
            )
            await conn.execute(
                "DELETE FROM chunks"
                " WHERE tenant_id = $1 AND document_id = $2 AND chunk_index >= $3",
                tenant_id,
                doc_id,
                len(chunks),
            )
            rows = [
                (
                    tenant_id,
                    doc_id,
                    chunk.index,
                    url,
                    title,
                    chunk.section_path,
                    language,
                    chunk.text,
                    chunk.content_hash,
                    np.asarray(vector, dtype=np.float32),
                    embedding_model,
                )
                for chunk, vector in zip(chunks, embeddings, strict=True)
                if vector is not None
            ]
            if rows:  # one round trip for the whole document, same transaction
                await conn.executemany(
                    """
                    INSERT INTO chunks (tenant_id, document_id, chunk_index, url, title,
                                        section_path, language, content, content_hash,
                                        embedding, embedding_model)
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
                    ON CONFLICT (tenant_id, document_id, chunk_index) DO UPDATE
                       SET url = EXCLUDED.url, title = EXCLUDED.title,
                           section_path = EXCLUDED.section_path, language = EXCLUDED.language,
                           content = EXCLUDED.content, content_hash = EXCLUDED.content_hash,
                           embedding = EXCLUDED.embedding,
                           embedding_model = EXCLUDED.embedding_model
                    """,
                    rows,
                )
            written = len(rows)
        return written

    async def delete_documents_not_in(self, tenant_id: str, keep_urls: Sequence[str]) -> int:
        async with self._db.tenant_tx(tenant_id) as conn:
            result: str = await conn.execute(
                "DELETE FROM documents WHERE tenant_id = $1 AND NOT (url = ANY($2::text[]))",
                tenant_id,
                list(keep_urls),
            )
        return int(result.split()[-1])

    async def hybrid_search(
        self,
        tenant_id: str,
        query: str,
        query_embedding: Sequence[float],
        *,
        top_k: int = 5,
        candidates: int = 30,
    ) -> list[RetrievedChunk]:
        async with self._db.tenant_tx(tenant_id) as conn:
            rows = await conn.fetch(
                _HYBRID_SQL,
                np.asarray(query_embedding, dtype=np.float32),
                tenant_id,
                query,
                candidates,
                top_k,
                RRF_K,
            )
        return [
            RetrievedChunk(
                chunk_id=r["id"],
                url=r["url"],
                title=r["title"],
                section_path=r["section_path"],
                content=r["content"],
                similarity=float(r["sim"]),
                score=float(r["score"]),
            )
            for r in rows
        ]
