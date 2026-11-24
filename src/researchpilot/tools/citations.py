"""Shared source-registry helpers for ResearchPilot.

The analyst and the writer must refer to the same sources with the same stable
identifiers. Keeping the registry logic in one place avoids drift between the
analysis facts and the final bibliography.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit, urlunsplit

__all__ = ["build_source_registry", "normalize_url"]


def normalize_url(url: str) -> str:
    """Normalize trivial URL differences for source de-duplication."""
    parts = urlsplit(url.strip())
    scheme = (parts.scheme or "https").lower()
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/") or "/"
    # Fragments never identify different content, while query strings can.
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def _author_text(source: dict[str, Any]) -> str:
    author = source.get("author") or source.get("authors")
    if isinstance(author, str):
        return author.strip()
    if isinstance(author, (list, tuple)):
        names = [str(name).strip() for name in author if str(name).strip()]
        return ", ".join(names)
    return ""


def _published_date(source: dict[str, Any]) -> Any:
    return source.get("published_date") or source.get("date")


def build_source_registry(
    sources: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Create a stable numbered citation registry from sources.

    Sources are numbered in the order supplied, starting at [1], and are
    de-duplicated by normalized URL. Source ids default to ``S1``, ``S2``, ...
    but an existing ``id`` on the source record is preserved.
    """
    registry: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    used_ids: set[str] = set()

    for source in sources:
        if not isinstance(source, dict):
            continue

        url = source.get("url")
        if not isinstance(url, str) or not url.strip():
            continue

        normalized_url = normalize_url(url)
        if normalized_url in seen_urls:
            continue
        seen_urls.add(normalized_url)

        reference = len(registry) + 1
        base_id = str(source.get("id") or f"S{reference}").strip() or f"S{reference}"
        source_id = base_id
        suffix = 2
        while source_id in used_ids:
            source_id = f"{base_id}-{suffix}"
            suffix += 1
        used_ids.add(source_id)

        registry.append(
            {
                "id": source_id,
                "reference": reference,
                "citation": f"[{reference}]",
                "title": str(source.get("title") or "Untitled source").strip(),
                "url": url.strip(),
                "normalized_url": normalized_url,
                "author": _author_text(source),
                "publisher": source.get("publisher"),
                "published_date": _published_date(source),
            }
        )

    return registry
