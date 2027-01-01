"""Shared source-registry helpers for ResearchPilot.

The analyst and the writer must refer to the same sources with the same stable
identifiers. Keeping the registry logic in one place avoids drift between the
analysis facts and the final bibliography.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit, urlunsplit

from researchpilot.schemas import ReportDraft


def is_source_url(url: str) -> bool:
    """Apply the same URL checks to newly found and previously cited pages."""
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme in {"http", "https"}
            and bool(parsed.hostname)
            and parsed.username is None
            and parsed.port != 0
            and not any(char.isspace() for char in url)
        )
    except ValueError:
        return False


def normalize_url(url: str) -> str:
    """Normalize trivial URL differences for source de-duplication."""
    parts = urlsplit(url.strip())
    scheme = (parts.scheme or "https").lower()
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/") or "/"
    # Fragments never identify different content, while query strings can.
    return urlunsplit((scheme, netloc, path, parts.query, ""))


def author_text(source: dict[str, Any]) -> str:
    author = source.get("author") or source.get("authors")
    if isinstance(author, str):
        return author.strip()
    if isinstance(author, (list, tuple)):
        names = [str(name).strip() for name in author if str(name).strip()]
        return ", ".join(names)
    return ""


def published_date(source: dict[str, Any]) -> Any:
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
                "author": author_text(source),
                "publisher": source.get("publisher"),
                "published_date": published_date(source),
            }
        )

    return registry


class UnknownCitations(ValueError):
    """Keep the rejected references available for the writer's correction pass."""

    def __init__(self, ids: set[str], urls: set[str]):
        self.ids = sorted(ids)
        self.urls = sorted(urls)
        super().__init__(f"Unknown source URLs or ids: {self.urls + self.ids}")


def resolve_sections(
    draft: ReportDraft, registry: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Convert paragraph references to stable ids, preserving order and removing duplicates."""
    by_url = {entry["url"]: entry["id"] for entry in registry}
    ids = set(by_url.values())
    invalid_ids: set[str] = set()
    invalid_urls: set[str] = set()
    sections = []
    for section in draft.sections:
        paragraphs = []
        for paragraph in section.paragraphs:
            references = []
            for value in paragraph.source_ids:
                if value in ids:
                    references.append(value)
                elif value in by_url:  # Earlier drafts used URLs in source_ids.
                    references.append(by_url[value])
                else:
                    invalid_ids.add(value)
            for url in paragraph.source_urls:
                if url in by_url:
                    references.append(by_url[url])
                else:
                    invalid_urls.add(url)
            paragraphs.append(
                {"text": paragraph.text, "source_ids": list(dict.fromkeys(references))}
            )
        sections.append({"heading": section.heading, "paragraphs": paragraphs})

    if invalid_ids or invalid_urls:
        raise UnknownCitations(invalid_ids, invalid_urls)
    return sections


def reference_numbers(
    references: list[str | int], registry: list[dict[str, Any]]
) -> list[int]:
    """Resolve ids, URLs and numbered markers once per paragraph."""
    index: dict[str, int] = {}
    for source in registry:
        if not str(source.get("reference", "")).isdigit():
            continue
        number = int(source["reference"])
        keys = [source.get("id"), source.get("citation"), str(number), f"[{number}]"]
        url = source.get("url")
        if isinstance(url, str) and url.strip():
            keys.extend(
                [url.strip(), source.get("normalized_url") or normalize_url(url)]
            )
        for key in keys:
            if key is not None:
                text = str(key).strip()
                index[text] = number
                index.setdefault(text.casefold(), number)

    numbers = []
    for reference in references:
        if isinstance(reference, bool):
            raise TypeError("Citation references must be numbers, source ids, or URLs.")
        text = str(reference).strip()
        number = index.get(text, index.get(text.casefold()))
        if number is None:
            raise ValueError(f"Unknown source reference: {reference!r}")
        numbers.append(number)
    return list(dict.fromkeys(numbers))
