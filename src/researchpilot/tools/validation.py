"""Prepare cited claims and reconcile model assessments with the original paragraphs."""

from typing import Any

from researchpilot.schemas import ClaimAssessment, FactualValidationReport


def _claim_payload(
    sections: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Flatten report paragraphs into checkable claims."""
    claims: list[dict[str, Any]] = []

    for section in sections:
        for paragraph in section.get("paragraphs", []):
            text = str(paragraph.get("text") or "").strip()
            if not text:
                continue

            source_ids = [
                str(source_id).strip()
                for source_id in paragraph.get("source_ids", [])
                if str(source_id).strip()
            ]
            index = len(claims)
            claims.append(
                {
                    "claim_index": index,
                    "text": text,
                    "source_ids": source_ids,
                }
            )

    return claims


def _evidence_payload(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract atomic facts and their evidence for the validator."""
    raw_facts = analysis.get("atomic_facts") or analysis.get("findings") or []
    if not isinstance(raw_facts, list):
        return []

    evidence: list[dict[str, Any]] = []
    for fact in raw_facts:
        if not isinstance(fact, dict) or not str(fact.get("evidence") or "").strip():
            continue
        evidence.append(
            {
                "statement": fact.get("statement") or fact.get("claim") or "",
                "evidence": fact.get("evidence") or "",
                "source_ids": fact.get("source_ids") or [],
                "source_urls": fact.get("source_urls") or [],
                "category": fact.get("category") or fact.get("theme") or "",
                "confidence": fact.get("confidence") or "medium",
            }
        )
    return evidence


def prepare_claims(
    sections: list[dict[str, Any]],
    analysis: dict[str, Any],
    registry: list[dict[str, Any]],
    language: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Split claims into those to send to Gemini and those already missing evidence."""
    french = language == "fr"
    claims = _claim_payload(sections)
    evidence = _evidence_payload(analysis)
    checkable = []
    known_ids = {source["id"] for source in registry}
    supported_ids = {
        source_id
        for item in evidence
        for source_id in item["source_ids"]
        if source_id in known_ids
    }
    unsupported: list[dict[str, Any]] = []
    for claim in claims:
        ids = set(claim["source_ids"])
        if not ids:
            reason = (
                "Ce paragraphe ne cite aucune source."
                if french
                else "No source id was cited for this claim."
            )
        elif not ids <= known_ids:
            reason = (
                "La source citée est inconnue."
                if french
                else "The claim cites an unknown source."
            )
        elif evidence and not ids <= supported_ids:
            reason = (
                "Certaines sources citées ne contiennent aucune preuve exploitable."
                if french
                else "No evidence was extracted for one or more cited sources."
            )
        else:
            checkable.append(claim)
            continue
        unsupported.append({**claim, "reason": reason})

    return checkable, evidence, unsupported


def unavailable_result(
    language: str,
    unsupported: list[dict[str, Any]],
    *,
    no_claims: bool = False,
    failed: bool = False,
) -> dict[str, Any]:
    """Report a skipped or failed check without overriding earlier rejections."""
    french = language == "fr"
    if failed:
        message = (
            "La vérification des faits n’a pas abouti."
            if french
            else "Factual validation could not be completed."
        )
    elif no_claims:
        message = (
            "Aucun paragraphe à vérifier."
            if french
            else "No factual claims were available for validation."
        )
    elif unsupported:
        message = (
            "Certaines affirmations manquent de preuves."
            if french
            else "Some claims lack a citation with usable evidence."
        )
    else:
        message = (
            "Aucune preuve exploitable dans l’analyse."
            if french
            else "No analysis evidence was available for validation."
        )

    return {
        "valid": False if unsupported else None,
        "checked_claims": 0,
        "unsupported_claims": unsupported,
        "scope_alignment": None,
        "message": message,
    }


def merge_assessments(
    report: FactualValidationReport,
    claims: list[dict[str, Any]],
    rejected: list[dict[str, Any]],
    language: str,
) -> dict[str, Any]:
    """Never allow a missing or duplicate assessment to hide a rejected claim."""
    french = language == "fr"
    unsupported = list(rejected)
    checkable = {claim["claim_index"] for claim in claims}
    assessments: dict[int, ClaimAssessment] = {}
    for assessment in report.assessments:
        index = assessment.claim_index
        # A later positive assessment must never override a rejection.
        if index in checkable and (
            index not in assessments or not assessment.supported
        ):
            assessments[index] = assessment

    for claim in claims:
        assessment = assessments.get(claim["claim_index"])
        if assessment is None:
            reason = (
                "Le validateur n’a pas évalué ce paragraphe."
                if french
                else "The validator did not assess this claim."
            )
            unsupported.append({**claim, "reason": reason})
        elif not assessment.supported:
            unsupported.append({**claim, "reason": assessment.reason})

    return {
        "valid": not unsupported,
        "checked_claims": len(assessments),
        "unsupported_claims": unsupported,
        "scope_alignment": report.scope_alignment,
        "scope_comment": report.scope_comment,
        "message": (
            (
                "Les preuves fournies étayent les affirmations vérifiées."
                if french
                else "All checked claims are supported by the supplied evidence."
            )
            if not unsupported
            else (
                f"Nombre d’affirmations à vérifier : {len(unsupported)}."
                if french
                else f"{len(unsupported)} claim(s) lack explicit evidence support."
            )
        ),
    }
