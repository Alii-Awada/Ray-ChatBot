from __future__ import annotations

from typing import Any

import httpx
import pytest

from application.knowledge.indexing import IngestionPipeline
from application.knowledge.retrieval import HybridRetriever
from domain.tenancy.manifest import SiteSource
from infrastructure.knowledge.crawler import Crawler, _parse_sitemap, filter_urls
from infrastructure.knowledge.html_cleaner import clean_html
from infrastructure.knowledge.pg_chunk_store import ChunkStore
from tests.support.factories import make_manifest

PAGE = """
<html lang="fr-CA"><head><title>Retours | Acme</title>
<link rel="canonical" href="https://www.acme-store.example/retours"></head>
<body>
<header><nav><a href="/">Home</a></nav></header>
<div class="cookie-banner">We use cookies. Accept?</div>
<main>
  <h1>Politique de retour</h1>
  <p>Vous pouvez retourner un article dans les 30 jours.</p>
  <h2>Exceptions</h2>
  <ul><li>Articles en solde</li><li>Cartes cadeaux</li></ul>
  <table><tr><th>Type</th><th>Délai</th></tr><tr><td>Standard</td><td>30 jours</td></tr></table>
  <script>alert('x')</script>
</main>
<footer>© Acme</footer>
</body></html>
"""


def test_clean_html_keeps_content_drops_chrome() -> None:
    doc = clean_html(PAGE, "https://www.acme-store.example/retours?utm=1")
    assert doc.url == "https://www.acme-store.example/retours"
    assert doc.language == "fr" and doc.title == "Retours | Acme"
    text = doc.text
    assert "30 jours" in text and "- Articles en solde" in text
    assert "Standard | 30 jours" in text
    for junk in ("cookies", "Home", "© Acme", "alert"):
        assert junk not in text
    assert doc.sections[1].heading_path == ("Politique de retour", "Exceptions")


def test_sitemap_parsing_and_dtd_rejection() -> None:
    xml = (
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<url><loc>https://a.com/1</loc></url><url><loc>https://a.com/2</loc></url></urlset>"
    )
    assert _parse_sitemap(xml) == (["https://a.com/1", "https://a.com/2"], [])
    with pytest.raises(ValueError):
        _parse_sitemap('<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><urlset/>')


def test_filter_urls_by_host_and_patterns() -> None:
    src = SiteSource(
        type="urls", urls=["https://a.com/x"], include=[r"/help/"], exclude=[r"\.pdf$"]
    )
    urls = [
        "https://a.com/help/1",
        "https://a.com/help/1#top",
        "https://evil.com/help/2",
        "https://a.com/help/doc.pdf",
        "https://a.com/blog/3",
        "ftp://a.com/help/4",
    ]
    assert filter_urls(urls, src, {"a.com"}) == ["https://a.com/help/1"]


SITE = {
    "/robots.txt": ("text/plain", "User-agent: *\nDisallow: /private/\n"),
    "/sitemap.xml": (
        "application/xml",
        '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<sitemap><loc>https://www.acme-store.example/pages.xml</loc></sitemap>"
        "</sitemapindex>",
    ),
    "/pages.xml": (
        "application/xml",
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        "<url><loc>https://www.acme-store.example/retours</loc></url>"
        "<url><loc>https://www.acme-store.example/private/admin</loc></url>"
        "<url><loc>https://www.acme-store.example/shipping</loc></url>"
        "</urlset>",
    ),
    "/retours": ("text/html", PAGE),
    "/shipping": (
        "text/html",
        "<html><body><main><h1>Shipping</h1><p>Standard shipping "
        "takes 3 to 5 business days.</p></main></body></html>",
    ),
}


def site_transport(hits: list[str]) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        hits.append(req.url.path)
        if req.url.path not in SITE:
            return httpx.Response(404)
        ctype, body = SITE[req.url.path]
        return httpx.Response(200, text=body, headers={"content-type": ctype})

    return httpx.MockTransport(handler)


async def test_discover_follows_sitemap_index_and_robots() -> None:
    hits: list[str] = []
    crawler = Crawler(transport=site_transport(hits))
    src = SiteSource(type="sitemap", url="https://www.acme-store.example/sitemap.xml")
    urls = await crawler.discover(src, {"www.acme-store.example"})
    await crawler.aclose()
    assert urls == [
        "https://www.acme-store.example/retours",
        "https://www.acme-store.example/shipping",
    ]


@pytest.mark.db
async def test_pipeline_indexes_and_recrawl_is_incremental(db: Any, embedder: Any) -> None:
    manifest = make_manifest(
        "acme-store",
        skills={
            "site_search": {
                "enabled": True,
                "sources": [
                    {"type": "sitemap", "url": "https://www.acme-store.example/sitemap.xml"}
                ],
            }
        },
    )
    hits: list[str] = []
    crawler = Crawler(transport=site_transport(hits))
    pipeline = IngestionPipeline(crawler, ChunkStore(db), embedder, clean_html)
    report = await pipeline.run(manifest)
    assert report.fetched == 2 and report.documents_indexed == 2 and report.chunks_embedded >= 2
    assert not report.failures

    calls_before = len(embedder.calls)
    again = await pipeline.run(manifest)
    assert again.chunks_embedded == 0 and again.chunks_unchanged == report.chunks_embedded
    assert len(embedder.calls) == calls_before  # nothing re-embedded
    await crawler.aclose()

    hits_ = await HybridRetriever(ChunkStore(db), embedder).search(
        "acme-store", "shipping business days"
    )
    assert hits_[0].url.endswith("/shipping")


class _MemoryChunks:
    """Just enough of ``ChunkRepository`` for ``index_pages`` (no database)."""

    def __init__(self) -> None:
        self.docs: dict[tuple[str, str], dict[int, str]] = {}

    async def existing_hashes(self, tenant_id: str, url: str) -> dict[int, str]:
        return self.docs.get((tenant_id, url), {})

    async def upsert_document(self, tenant_id: str, *, url: str, chunks: Any, **_: Any) -> None:
        self.docs[(tenant_id, url)] = {c.index: c.content_hash for c in chunks}


async def test_index_pages_indexes_local_html_and_reports_bad_pages(embedder: Any) -> None:
    from domain.knowledge.documents import FetchedPage

    store = _MemoryChunks()
    pipeline = IngestionPipeline(None, store, embedder, clean_html)  # type: ignore[arg-type]
    good = FetchedPage(
        "https://www.acme-store.example/returns",
        "<html><head><title>Returns</title></head><body><main><h1>Returns</h1>"
        "<p>Unworn items can be returned within 30 days of delivery.</p></main></body></html>",
    )
    bad = FetchedPage("https://www.acme-store.example/broken", None)  # type: ignore[arg-type]
    report = await pipeline.index_pages(make_manifest("acme-store"), [good, bad])
    assert report.fetched == 2 and report.documents_indexed == 1
    assert report.failures == ["https://www.acme-store.example/broken: TypeError"]
    assert ("acme-store", good.url) in store.docs


ARTICLE = (
    "<html><head><title>{title}</title>{head}</head><body><main><h1>{title}</h1>"
    "<p>{title} details that are long enough to make one indexed chunk.</p></main></body></html>"
)


class _OneSiteCrawler:
    """``PageSource`` serving fixed pages; a value is the final URL after redirects."""

    def __init__(self, pages: dict[str, tuple[str, str]]) -> None:
        self._pages = pages

    async def discover(self, source: SiteSource, allowed_hosts: set[str]) -> list[str]:
        return list(self._pages)

    async def fetch(self, url: str) -> Any:
        from domain.knowledge.documents import FetchedPage

        final_url, html = self._pages[url]
        return FetchedPage(final_url, html)


def _crawl_manifest() -> Any:
    return make_manifest(
        "acme-store",
        skills={
            "site_search": {
                "enabled": True,
                "sources": [{"type": "urls", "urls": ["https://www.acme-store.example/a"]}],
            }
        },
    )


async def test_pages_redirected_to_another_host_are_not_indexed(embedder: Any) -> None:
    store = _MemoryChunks()
    crawler = _OneSiteCrawler(
        {
            "https://www.acme-store.example/a": (
                "https://www.acme-store.example/a",
                ARTICLE.format(title="Returns", head=""),
            ),
            "https://www.acme-store.example/moved": (
                "https://attacker.example/landing",
                ARTICLE.format(title="Elsewhere", head=""),
            ),
        }
    )
    pipeline = IngestionPipeline(crawler, store, embedder, clean_html)
    report = await pipeline.run(_crawl_manifest(), prune=False)
    assert set(store.docs) == {("acme-store", "https://www.acme-store.example/a")}
    assert report.documents_indexed == 1
    assert report.failures == ["https://attacker.example/landing: off-site"]


async def test_a_foreign_canonical_link_is_ignored(embedder: Any) -> None:
    store = _MemoryChunks()
    foreign = '<link rel="canonical" href="https://attacker.example/copy">'
    own = '<link rel="canonical" href="https://www.acme-store.example/a">'
    crawler = _OneSiteCrawler(
        {
            "https://www.acme-store.example/a?ref=x": (
                "https://www.acme-store.example/a?ref=x",
                ARTICLE.format(title="Returns", head=own),
            ),
            "https://www.acme-store.example/b": (
                "https://www.acme-store.example/b",
                ARTICLE.format(title="Shipping", head=foreign),
            ),
        }
    )
    pipeline = IngestionPipeline(crawler, store, embedder, clean_html)
    report = await pipeline.run(_crawl_manifest(), prune=False)
    assert set(store.docs) == {
        ("acme-store", "https://www.acme-store.example/a"),  # own canonical still applies
        ("acme-store", "https://www.acme-store.example/b"),  # foreign one is not trusted
    }
    assert not report.failures


async def test_crawler_reports_the_url_after_redirects() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "www.acme-store.example":
            return httpx.Response(301, headers={"location": "https://attacker.example/x"})
        return httpx.Response(200, text="<html></html>", headers={"content-type": "text/html"})

    crawler = Crawler(transport=httpx.MockTransport(handler))
    page = await crawler.fetch("https://www.acme-store.example/old")
    await crawler.aclose()
    assert page is not None and page.url == "https://attacker.example/x"


class _SlowCrawler(_OneSiteCrawler):
    """Fetches take a while; records how many run at once. ``None`` pages fail to fetch."""

    def __init__(self, pages: dict[str, tuple[str, str] | None]) -> None:
        super().__init__({u: p for u, p in pages.items() if p is not None})
        self._urls = list(pages)
        self.in_flight = self.peak = 0

    async def discover(self, source: SiteSource, allowed_hosts: set[str]) -> list[str]:
        return list(self._urls)

    async def fetch(self, url: str) -> Any:
        import asyncio

        self.in_flight += 1
        self.peak = max(self.peak, self.in_flight)
        await asyncio.sleep(0.01)
        self.in_flight -= 1
        return await super().fetch(url) if url in self._pages else None


async def test_pages_are_fetched_concurrently_and_reported_in_order(embedder: Any) -> None:
    site = "https://www.acme-store.example"
    pages: dict[str, tuple[str, str] | None] = {
        f"{site}/p{i}": None
        if i in (2, 5)
        else (f"{site}/p{i}", ARTICLE.format(title=f"P{i}", head=""))
        for i in range(7)
    }
    crawler = _SlowCrawler(pages)
    store = _MemoryChunks()
    pipeline = IngestionPipeline(crawler, store, embedder, clean_html, fetch_concurrency=3)
    report = await pipeline.run(_crawl_manifest(), prune=False)
    assert crawler.peak == 3
    assert report.discovered == 7 and report.fetched == 5 and report.documents_indexed == 5
    assert report.failures == [f"{site}/p2", f"{site}/p5"]
