"""Compare the plan to grounded evidence and to supported final paragraphs."""

from typing import Any

from researchpilot.schemas import FactualValidationReport


def fact_counts(
    plan: list[dict[str, str]], facts: list[dict[str, Any]]
) -> dict[str, int]:
    """Count a repeated statement once, even if multiple pages support it."""
    statements: dict[str, set[str]] = {topic["heading"]: set() for topic in plan}
    headings = {heading.casefold(): heading for heading in statements}
    for fact in facts:
        key = fact["category"].strip().casefold()
        if key in headings:
            heading = headings[key]
            statements[heading].add(" ".join(fact["statement"].casefold().split()))
    return {heading: len(items) for heading, items in statements.items()}


def evidence_gaps(
    plan: list[dict[str, str]], facts: list[dict[str, Any]], target: int
) -> list[dict[str, str]]:
    counts = fact_counts(plan, facts)
    return sorted(
        (topic for topic in plan if counts[topic["heading"]] < target),
        key=lambda topic: counts[topic["heading"]],
    )


def assess_coverage(
    plan: list[dict[str, str]],
    report: FactualValidationReport,
    claims: list[dict[str, Any]],
    unsupported: list[dict[str, Any]],
) -> list[bool | None]:
    """Ignore unknown indices and never count an unsupported paragraph."""
    valid = {c["claim_index"] for c in claims} - {c["claim_index"] for c in unsupported}
    covered = set()
    assessed = set()
    for item in report.assessments:
        if (
            item.claim_index in valid
            and item.supported
            and item.topic_indices is not None
        ):
            assessed.add(item.claim_index)
            covered.update(item.topic_indices)
    return [
        True if i in covered else (False if valid == assessed else None)
        for i in range(len(plan))
    ]
