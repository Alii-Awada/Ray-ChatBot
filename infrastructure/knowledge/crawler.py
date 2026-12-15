"""URL discovery (sitemaps, seed lists) and polite fetching with robots.txt support.

Phase 1 fetches with plain HTTP only. The headless-browser fallback for JS-rendered
pages (Playwright) is a Phase 2 item.
"""

from __future__ import annotations

import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from domain.knowledge.documents import FetchedPage, on_allowed_host
from domain.tenancy.manifest import SiteSource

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
