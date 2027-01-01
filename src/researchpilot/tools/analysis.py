"""Prepare the pages read by the analyst and reconcile the resulting source ids."""

from typing import Any

from researchpilot.schemas import AnalysisReport
from researchpilot.tools.citations import build_source_registry, normalize_url
from researchpilot.tools.research import tavily_tools


class UnreadableSources(RuntimeError):
    """No page from this batch could be read."""


def prepare_sources(
    sources: list[dict[str, Any]], page_chars: int | None = None
) -> tuple[str, list[dict[str, Any]]]:
    """Keep original ids when extraction returns a subset or a different ordering."""
    registry = build_source_registry(sources)
    if not registry:
        raise ValueError("At least one source with a valid URL is required.")

    urls = [source["url"] for source in registry]
    response = (
        tavily_tools.read_pages(urls, page_chars)
        if page_chars
        else tavily_tools.extract_page_content(urls)
    )
    pages = response["results"]
    if not pages:
        raise UnreadableSources("No source content could be retrieved for analysis.")

    by_url = {normalize_url(page["url"]): page["raw_content"] for page in pages}
    # Keep exactly what was shown to the analyst, indexed by the original ids.
    # This registry is private to analysis and is never part of the public report.
    readable = [
        {**entry, "raw_content": by_url[entry["normalized_url"]]}
        for entry in registry
        if entry["normalized_url"] in by_url
    ]
    if not readable:
        raise UnreadableSources("Retrieved pages did not contain readable content.")

    sections = [
        f"SOURCE ID: {entry['id']}\nSOURCE URL: {entry['url']}\n"
        f"SOURCE CONTENT:\n{entry['raw_content']}"
        for entry in readable
    ]
    return "\n\n---\n\n".join(sections), readable


def normalize_report_sources(
    report: AnalysisReport, registry: list[dict[str, Any]]
) -> AnalysisReport:
    """Resolve ids and URLs against the readable registry only."""
    by_id = {entry["id"]: entry for entry in registry}
    by_url = {entry["normalized_url"]: entry for entry in registry}

    def resolve(url: str, supplied_id: str = "") -> dict[str, Any]:
        source = by_url.get(normalize_url(url))
        if source is None:
            raise ValueError(
                f"The analysis contains invalid or unsourced references: {url}"
            )
        if supplied_id.strip() and supplied_id.strip() != source["id"]:
            raise ValueError("Conflicting source id and URL.")
        return source

    for summary in report.source_summaries:
        source = resolve(summary.source_url, summary.source_id)
        summary.source_url, summary.source_id = source["url"], source["id"]

    for fact in report.atomic_facts:
        # Older responses may supply a URL in the source_ids field.
        ids = [
            (by_id.get(value.strip()) or resolve(value))["id"]
            for value in fact.source_ids
        ]
        url_ids = [resolve(url)["id"] for url in fact.source_urls]
        if ids and url_ids and set(ids) != set(url_ids):
            raise ValueError("Conflicting source ids and URLs for the same fact.")
        if not ids and not url_ids:
            raise ValueError(
                f"The analysis contains invalid or unsourced facts: {fact.statement}"
            )
        fact.source_ids = list(dict.fromkeys(ids or url_ids))
        fact.source_urls = [by_id[source_id]["url"] for source_id in fact.source_ids]

    for conflict in report.contradictions:
        a = resolve(conflict.source_a_url, conflict.source_a_id)
        b = resolve(conflict.source_b_url, conflict.source_b_id)
        if a["id"] == b["id"]:
            raise ValueError("A contradiction must cite two distinct sources.")
        conflict.source_a_url, conflict.source_a_id = a["url"], a["id"]
        conflict.source_b_url, conflict.source_b_id = b["url"], b["id"]

    return report
