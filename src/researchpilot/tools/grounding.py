"""Verify analyst excerpts against the actual, per-source extraction."""

import re
import unicodedata
from typing import Any

from researchpilot.schemas import AnalysisReport, GroundedAnalysis, GroundingSummary


class NoGroundedEvidence(ValueError):
    """There is no traceable evidence to send to the writer."""


def _normalize(text: str) -> str:
    # Preserve case, punctuation, signs and accents. Only spacing and equivalent
    # Unicode representations may differ from the extracted text.
    return " ".join(unicodedata.normalize("NFC", text).split())


def _contains(page: str, excerpt: str) -> bool:
    """Match one literal passage without cutting through words or numbers."""
    if not any(c.isalnum() for c in excerpt):
        return False
    start = r"(?<!\w)" if excerpt[0].isalnum() else ""
    end = r"(?!\w)" if excerpt[-1].isalnum() else ""
    if excerpt[0].isdigit():
        start += r"(?<!\d[.,])(?<![+−-])"
    if excerpt[-1].isdigit():
        end += r"(?![.,]\d)"
    return re.search(start + re.escape(excerpt) + end, page) is not None


def ground_report(
    report: AnalysisReport, registry: list[dict[str, Any]], *, allow_empty: bool = False
) -> GroundedAnalysis:
    """Check each normalized source id independently. Never reassign a quote."""
    pages = {entry["id"]: _normalize(entry["raw_content"]) for entry in registry}
    urls = {entry["id"]: entry["url"] for entry in registry}
    kept = []
    removed = 0
    for fact in report.atomic_facts:
        excerpt = _normalize(fact.evidence)
        matches = [
            source_id
            for source_id in fact.source_ids
            if _contains(pages[source_id], excerpt)
        ]
        if not matches:
            continue
        removed += len(fact.source_ids) - len(matches)
        kept.append(
            fact.model_copy(
                update={
                    "source_ids": matches,
                    "source_urls": [urls[source_id] for source_id in matches],
                    "evidence": excerpt,
                }
            )
        )

    if not kept and not allow_empty:
        raise NoGroundedEvidence("No evidence excerpts matched the cited pages.")

    return GroundedAnalysis(
        source_summaries=report.source_summaries,
        atomic_facts=kept,
        contradictions=report.contradictions,
        grounding=GroundingSummary(
            kept_facts=len(kept),
            discarded_facts=len(report.atomic_facts) - len(kept),
            removed_attributions=removed,
        ),
    )
