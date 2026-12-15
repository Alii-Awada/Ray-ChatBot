"""Site documents as the knowledge context sees them, and the ports that produce them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlsplit

from domain.knowledge.chunking import Section
from domain.tenancy.manifest import SiteSource


def on_allowed_host(url: str, allowed_hosts: set[str]) -> bool:
    """Whether ``url`` is an http(s) page on one of the tenant's hosts (exact host match).

    Only such pages may be crawled or indexed: content from any other host would be stored,
    searched and cited as the tenant's own.
    """
    parts = urlsplit(url)
    return parts.scheme in {"http", "https"} and (parts.hostname or "").lower() in allowed_hosts


@dataclass(frozen=True)
class FetchedPage:
    url: str
    html: str


@dataclass(frozen=True)
class CleanDocument:
    url: str
    title: str
    language: str
    sections: list[Section]

    @property
    def text(self) -> str:
        return "\n\n".join(s.text for s in self.sections)


class PageSource(Protocol):
    """Discovers a tenant's public URLs and fetches them (robots-aware)."""

    async def discover(self, source: SiteSource, allowed_hosts: set[str]) -> list[str]: ...

    async def fetch(self, url: str) -> FetchedPage | None: ...


class HtmlCleaner(Protocol):
    """Turns raw HTML into a heading-structured document."""

    def __call__(self, html: str, url: str, default_language: str = "en") -> CleanDocument: ...


class PageObserver(Protocol):
    """Told about every page the pipeline indexed, with its raw HTML (e.g. to read products).

    ``url`` is the stored document URL (the canonical one when it is on the tenant's hosts).
    """

    async def page_indexed(self, tenant_id: str, url: str, html: str) -> None: ...
