from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from domain.tenancy import normalize_origin
from infrastructure.configuration import IngestSettings
from infrastructure.tenancy import (
    ManifestError,
    load_manifest,
    load_manifest_dir,
)
from tests.support.factories import make_manifest

REPO = Path(__file__).resolve().parents[3]

VALID = """
tenant_id: acme-store
version: 3
widget_key: pk_live_acme_0123456789abcdef
allowed_origins: ["https://www.acme.com/", "https://Shop.acme.com"]
skills:
  page_navigator:
    links:
      returns: "https://www.acme.com/help/returns"
  handoff:
    channels:
      email: support@acme.com
      url: "https://help.acme.com/contact"
"""


def test_valid_manifest_normalizes_origins() -> None:
    m = load_manifest(VALID)
    assert m.allowed_origins == ["https://www.acme.com", "https://shop.acme.com"]
    assert {"www.acme.com", "shop.acme.com", "help.acme.com"} <= m.allowed_hosts()


def test_example_tenant_manifests_are_valid() -> None:
    manifests = load_manifest_dir(REPO / "tenants")
    assert manifests, "expected at least one example tenant"


@pytest.mark.parametrize(
    ("patch", "needle"),
    [
        ("tenant_id: Acme Store", "tenant_id"),
        ("allowed_origins: ['https://acme.com/path']", "must not contain a path"),
        ("allowed_origins: []", "allowed_origins"),
        ("widget_key: short", "widget_key"),
        ("unknown_key: 1", "unknown_key"),
        ("branding: {primary_color: red}", "primary_color"),
        ("branding: {accent_color: 'url(https://x.example/a.png)'}", "accent_color"),
        ("branding: {heading_font: 'Comic Sans; color: red'}", "heading_font"),
        ("branding: {corner_radius: 99}", "corner_radius"),
        (
            "skills: {account_lookup: {enabled: true, provider_base_url: 'https://api.acme.com'}}",
            "requires an 'auth' block",
        ),
        ("skills: {site_search: {sources: [{type: sitemap}]}}", "requires 'url'"),
        (
            "skills: {site_search: {sources: "
            "[{type: urls, urls: ['https://a.com'], include: ['(']}]}}",
            "invalid regex",
        ),
    ],
)
def test_invalid_manifests_rejected(patch: str, needle: str) -> None:
    key = patch.split(":", 1)[0]
    lines = VALID.strip().splitlines()
    lines = lines[: lines.index("skills:")]  # drop the nested skills block entirely
    lines = [ln for ln in lines if not ln.startswith(key + ":")]
    text = "\n".join([*lines, patch])
    with pytest.raises(ManifestError, match=needle):
        load_manifest(text)


def test_duplicate_widget_keys_rejected(tmp_path: Path) -> None:
    (tmp_path / "a.yaml").write_text(VALID)
    (tmp_path / "b.yaml").write_text(VALID.replace("tenant_id: acme-store", "tenant_id: other"))
    with pytest.raises(ManifestError, match="duplicate widget_key"):
        load_manifest_dir(tmp_path)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://shop.example", "https://shop.example"),
        ("https://shop.example/", "https://shop.example"),
        ("HTTPS://Shop.Example", "https://shop.example"),
        ("http://localhost:8080", "http://localhost:8080"),
        ("http://LOCALHOST:8080/", "http://localhost:8080"),
    ],
)
def test_configured_and_request_origins_are_normalized_alike(raw: str, expected: str) -> None:
    """An ``Origin`` header matches its manifest entry whatever case or trailing slash."""
    assert normalize_origin(raw) == expected
    assert normalize_origin(f"  {raw}  ") == expected
    assert make_manifest(allowed_origins=[raw]).allowed_origins == [expected]


def test_a_missing_origin_normalizes_to_none() -> None:
    assert normalize_origin(None) is None
    assert normalize_origin("") is None


def test_view_order_needs_its_cart_page_and_its_hosts_are_linkable() -> None:
    with pytest.raises(ValidationError, match=r"view_order\.enabled requires cart_url"):
        make_manifest(skills={"view_order": {"enabled": True}})
    m = make_manifest(
        skills={
            "view_order": {
                "enabled": True,
                "cart_url": "https://orders.acme.example/cart",
                "track_url": "https://track.acme.example/t",
            }
        }
    )
    assert m.skills.enabled_names()[-2:] == ["view_order", "handoff"]
    assert {"orders.acme.example", "track.acme.example"} <= m.allowed_hosts()


PLACEHOLDERS = """
tenant_id: acme-store
version: 1
widget_key: pk_live_acme_0123456789abcdef
allowed_origins: ["http://localhost:8080", "${BASE_URL}"]
skills:
  page_navigator:
    links:
      menu: "${BASE_URL}/menu"
  handoff:
    channels:
      url: "${BASE_URL}/contact"
"""


def test_base_url_placeholders_are_filled_and_allowed() -> None:
    m = load_manifest(PLACEHOLDERS, {"BASE_URL": "https://demo.example.ms"})
    assert m.allowed_origins == ["http://localhost:8080", "https://demo.example.ms"]
    assert str(m.skills.page_navigator.links["menu"]) == "https://demo.example.ms/menu"
    # Left at its default, BASE_URL is the localhost origin already listed: kept once.
    assert load_manifest(PLACEHOLDERS).allowed_origins == ["http://localhost:8080"]


def test_placeholder_values_cannot_change_the_manifest_structure() -> None:
    # Filled in after parsing: a value with YAML in it stays one (here invalid) string.
    with pytest.raises(ManifestError, match="pk_evil/menu"):
        load_manifest(PLACEHOLDERS, {"BASE_URL": "https://a.example\nwidget_key: pk_evil"})
    with pytest.raises(ManifestError, match="unknown placeholder"):
        load_manifest(PLACEHOLDERS.replace("${BASE_URL}/menu", "${SECRET}/menu"))


def test_demo_manifest_links_follow_base_url() -> None:
    url = "https://demo1234-8080.use.devtunnels.ms"
    m = load_manifest(REPO / "tenants" / "demo-store.yaml", {"BASE_URL": url})
    assert url in m.allowed_origins and "http://localhost:8080" in m.allowed_origins
    assert str(m.skills.suggest_items.checkout_url) == f"{url}/order"
    # The crawl source stays on localhost: ingestion reads the site from inside Docker.
    assert str(m.skills.site_search.sources[0].url) == "http://localhost:8080/sitemap.xml"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://demo1234-8080.use.devtunnels.ms/", "https://demo1234-8080.use.devtunnels.ms"),
        ("http://localhost:8080", "http://localhost:8080"),
    ],
)
def test_base_url_setting_is_normalized(raw: str, expected: str) -> None:
    assert IngestSettings(base_url=raw).base_url == expected


@pytest.mark.parametrize("raw", ["localhost:8080", "ftp://x.example", "https://x.example/app"])
def test_bad_base_url_setting_is_rejected(raw: str) -> None:
    with pytest.raises(ValidationError, match="BASE_URL"):
        IngestSettings(base_url=raw)


def test_public_url_maps_crawled_pages_only() -> None:
    url = "https://demo1234-8080.use.devtunnels.ms"
    m = load_manifest(REPO / "tenants" / "demo-store.yaml", {"BASE_URL": url})
    assert m.public_url("http://localhost:8080/menu?x=1#top") == f"{url}/menu?x=1#top"
    assert m.public_url("https://other.example/menu") == "https://other.example/menu"
    # At the default BASE_URL the crawl and public addresses are the same: nothing changes.
    local = load_manifest(REPO / "tenants" / "demo-store.yaml")
    assert local.public_url("http://localhost:8080/menu") == "http://localhost:8080/menu"


def test_public_url_must_be_an_allowed_origin() -> None:
    with pytest.raises(ValidationError, match="public_url must be one of allowed_origins"):
        make_manifest(
            skills={
                "site_search": {
                    "sources": [
                        {
                            "type": "sitemap",
                            "url": "https://www.acme-store.example/sitemap.xml",
                            "public_url": "https://evil.example",
                        }
                    ]
                }
            }
        )
