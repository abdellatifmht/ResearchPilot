import json
import logging
import re
from typing import Any, Literal, cast

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from pydantic import BaseModel, Field

from researchpilot.agents.validator import validate_factual_support
from researchpilot.tools.citations import build_source_registry
from researchpilot.tools.write import ReportWritingTools
from researchpilot.utils import get_gemini_api_key

logger = logging.getLogger(__name__)


class ReportParagraph(BaseModel):
    """A report paragraph and the source ids supporting it."""

    text: str = Field(min_length=1)
    source_ids: list[str] = Field(
        default_factory=list,
        description=("Stable source ids such as S1 or S2. Prefer these over URLs."),
    )
    source_urls: list[str] = Field(
        default_factory=list,
        description="Legacy URL citations; prefer source_ids.",
    )


class ReportSection(BaseModel):
    """A thematic section in the report."""

    heading: str = Field(min_length=1)
    paragraphs: list[ReportParagraph] = Field(min_length=1)


class ReportDraft(BaseModel):
    """Structured draft returned by the language model."""

    title: str = Field(min_length=1)
    introduction: str = Field(min_length=1)
    sections: list[ReportSection] = Field(min_length=1)
    conclusion: str = Field(min_length=1)


WRITER_PROMPT = """
You are the Writer Agent of ResearchPilot.

Produce a complete, detailed research report, not an executive summary. Use only
the supplied analysis and source metadata. The input contains atomic facts with
evidence, findings grouped by thematic category, source summaries, and any
detected contradictions.

STRICT SOURCE RULES:
- Cite sources only through the stable ids listed in available_sources
  (for example S1, S2, S3).
- Never invent, modify, or reconstruct a source id or URL.
- Every id must correspond to a source in available_sources.
- Prefer source_ids. Do not output full URLs unless an id is unavailable.
- Do not cite URLs found in your pretrained knowledge or in unrelated context.
- If the supplied sources do not support a claim, qualify the claim or omit it.
- Facts marked with low confidence must be presented cautiously or omitted.

TITLE AND SCOPE RULES:
- The title must accurately describe the categories actually covered.
- Do not call the report a ranking, a "best of", or a selection unless the
  analysis contains explicit criteria or rankings.
- If several unrelated categories are covered, use a neutral title and explain
  the scope in the introduction.
- Do not mix unrelated works under an evaluative title without justification.

Requirements:
- Write in the requested output language.
- Do not invent facts, quotations, sources, dates, or URLs.
- Cover every atomic fact at least once. Do not omit facts to make the report
  shorter.
- Create one thematic section per category in organized_findings. Merge only
  closely related categories, and preserve every distinct theme.
- Develop each fact into readable prose, preferably in its own paragraph or in
  a small cluster of closely related facts. State the finding, use the evidence
  or context to explain it, and explain its significance. Do not compress
  unrelated facts into one sentence, copy the fact statements, or turn the
  report into a bullet list.
- Use the source summaries to add context and comparisons, without introducing
  facts that are absent from the analysis.
- If contradictions exist, discuss each one in a dedicated section and explain
  the competing positions without declaring a false winner.
- Keep the introduction focused on the research question, scope, and themes.
  It should be one or two substantial paragraphs.
- Write a conclusion that synthesizes the main findings, limitations, and
  practical implications without adding new facts.
- For each factual paragraph, include the source id(s) supporting it.
- Do not add citations merely to use every available source. Cite only sources
  that support the paragraph.
- Aim for the target length in coverage_requirements when the evidence supports
  it. Never pad, repeat, or add generic filler.
- Do not present translated evidence as a verbatim quotation; paraphrase it.
- Return only the structured report.
"""

llm = ChatGoogleGenerativeAI(
    model="gemini-3.5-flash-lite",
    api_key=get_gemini_api_key(),
)
structured_llm = llm.with_structured_output(ReportDraft)


def _language_name(language: str) -> str:
    """Convert common language codes to readable language names."""
    names = {
        "fr": "French",
        "en": "English",
        "ar": "Arabic",
        "es": "Spanish",
        "de": "German",
        "it": "Italian",
        "pt": "Portuguese",
        "nl": "Dutch",
        "ru": "Russian",
        "zh": "Chinese",
        "ja": "Japanese",
        "ko": "Korean",
        "tr": "Turkish",
    }
    code = (language or "en").strip().lower().split("-")[0]
    return names.get(code, code)


def _analysis_payload(analysis: dict[str, Any] | BaseModel) -> dict[str, Any]:
    """Normalize the analysis result to a dictionary."""
    if isinstance(analysis, BaseModel):
        return analysis.model_dump()
    if isinstance(analysis, dict):
        return analysis
    raise TypeError("analysis must be a dictionary or a Pydantic model")


def _source_urls(sources: list[dict[str, Any]]) -> set[str]:
    """Collect exact, non-empty URLs from source records."""
    return {
        url.strip()
        for source in sources
        if isinstance(source, dict)
        for url in [source.get("url")]
        if isinstance(url, str) and url.strip()
    }


def _draft_word_count(draft: ReportDraft) -> int:
    """Count the prose words in a draft, including title and conclusion."""
    parts = [draft.title, draft.introduction, draft.conclusion]
    parts.extend(
        paragraph.text for section in draft.sections for paragraph in section.paragraphs
    )
    return len(re.findall(r"\b[\w'-]+\b", " ".join(parts)))


def _draft_to_sections(draft: ReportDraft) -> list[dict[str, Any]]:
    """Convert the structured LLM draft to ReportWritingTools' input format."""
    return [
        {
            "heading": section.heading,
            "paragraphs": [
                {
                    "text": paragraph.text,
                    **(
                        {
                            "source_ids": list(
                                paragraph.source_ids or paragraph.source_urls
                            )
                        }
                        if paragraph.source_ids or paragraph.source_urls
                        else {}
                    ),
                    **(
                        {"source_urls": list(paragraph.source_urls)}
                        if paragraph.source_urls
                        else {}
                    ),
                }
                for paragraph in section.paragraphs
            ],
        }
        for section in draft.sections
    ]


def _draft_report(
    analysis: dict[str, Any],
    sources: list[dict[str, Any]],
    language: str,
    user_query: str | None,
    organized_findings: dict[str, list[dict[str, Any]]],
    validation_feedback: dict[str, Any] | None = None,
    registry: list[dict[str, Any]] | None = None,
) -> ReportDraft:
    """Ask the LLM for a structured report draft."""
    active_registry = registry or build_source_registry(sources)
    request = {
        "requested_language": _language_name(language),
        "language_code": language,
        "research_question": user_query or analysis.get("research_question", ""),
        "analysis": analysis,
        "organized_findings": organized_findings,
        "validation_feedback": validation_feedback or {},
        "available_sources": [
            {
                key: source.get(key)
                for key in ("id", "url", "title", "author", "publisher")
                if source.get(key) is not None
            }
            | (
                {"published_date": source.get("published_date") or source.get("date")}
                if source.get("published_date") or source.get("date")
                else {}
            )
            for source in active_registry
            if isinstance(source, dict) and source.get("id") and source.get("url")
        ],
    }

    response = structured_llm.invoke(
        [
            SystemMessage(content=WRITER_PROMPT),
            HumanMessage(
                content=json.dumps(
                    request,
                    ensure_ascii=False,
                    default=str,
                )
            ),
        ]
    )
    return cast(ReportDraft, response)


def _find_unsupported_urls(
    draft: ReportDraft,
    available_urls: set[str],
) -> list[str]:
    """Return source URLs cited by the draft but absent from the source list."""
    invalid: set[str] = set()

    for section in draft.sections:
        for paragraph in section.paragraphs:
            for url in paragraph.source_urls:
                normalized = url.strip()
                if normalized not in available_urls:
                    invalid.add(normalized)

    return sorted(invalid)


def _find_unsupported_source_ids(
    draft: ReportDraft,
    available_ids: set[str],
    available_urls: set[str] | None = None,
) -> list[str]:
    """Return source ids cited by the draft but absent from the registry."""
    invalid: set[str] = set()

    for section in draft.sections:
        for paragraph in section.paragraphs:
            for source_id in paragraph.source_ids:
                normalized = source_id.strip()
                if normalized in available_ids:
                    continue
                # Legacy drafts may put a URL in source_ids; accept it when it
                # matches a supplied source URL.
                if available_urls and normalized in available_urls:
                    continue
                invalid.add(normalized)

    return sorted(invalid)


def _urls_to_source_ids(
    sections: list[dict[str, Any]],
    registry: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Replace source URLs in paragraph metadata with registry source IDs."""
    valid_ids = {str(source["id"]).strip() for source in registry if source.get("id")}
    url_to_id = {
        str(source["url"]).strip(): str(source["id"])
        for source in registry
        if source.get("url") and source.get("id")
    }

    converted: list[dict[str, Any]] = []

    for section in sections:
        new_section = {**section}
        paragraphs = []

        for paragraph in section.get("paragraphs", []):
            item = {**paragraph}

            raw_ids = item.pop("source_ids", [])
            raw_urls = item.pop("source_urls", [])
            references = [
                *(raw_ids if isinstance(raw_ids, list) else [raw_ids]),
                *(raw_urls if isinstance(raw_urls, list) else [raw_urls]),
            ]
            references = [reference for reference in references if reference]

            if references:
                unknown: list[Any] = []
                source_ids: list[str] = []

                for reference in references:
                    if not isinstance(reference, str):
                        unknown.append(reference)
                        continue

                    text = reference.strip()
                    source_id = text if text in valid_ids else url_to_id.get(text)
                    if source_id is None:
                        unknown.append(text)
                        continue

                    if source_id not in source_ids:
                        source_ids.append(source_id)

                if unknown:
                    raise ValueError(f"Unknown source URLs or ids: {unknown}")

                item["source_ids"] = source_ids

            paragraphs.append(item)

        new_section["paragraphs"] = paragraphs
        converted.append(new_section)

    return converted


def generate_report(
    analysis: dict[str, Any] | BaseModel,
    sources: list[dict[str, Any]],
    language: str = "en",
    user_query: str | None = None,
    output_format: Literal["markdown", "md", "pdf"] | None = "markdown",
    filename: str | None = None,
    output_dir: str = "reports",
) -> dict[str, Any]:
    """Draft, format, validate, and optionally export the research report."""
    language = language.strip().lower() if isinstance(language, str) else "en"
    language = language or "en"

    if not sources:
        raise ValueError("At least one source is required to write a cited report.")

    analysis_data = _analysis_payload(analysis)
    available_urls = _source_urls(sources)
    if not available_urls:
        raise ValueError("At least one source with a valid URL is required.")

    # Create one utility instance and reuse it for every report operation.
    active_tools = ReportWritingTools(
        output_dir=output_dir,
        language=language,
    )

    raw_findings = (
        analysis_data.get("atomic_facts") or analysis_data.get("findings") or []
    )
    findings = (
        [item for item in raw_findings if isinstance(item, dict)]
        if isinstance(raw_findings, list)
        else []
    )
    grouped_findings = active_tools.organize_findings(findings) if findings else {}

    registry = active_tools.build_citation_registry(sources)
    available_ids = {str(source["id"]) for source in registry if source.get("id")}

    draft = _draft_report(
        analysis=analysis_data,
        sources=sources,
        language=language,
        user_query=user_query,
        organized_findings=grouped_findings,
        registry=registry,
    )

    invalid_ids = _find_unsupported_source_ids(
        draft,
        available_ids,
        available_urls,
    )
    invalid_urls = _find_unsupported_urls(draft, available_urls)

    if invalid_ids or invalid_urls:
        logger.warning(
            "Draft cited unsupported sources; retrying once. ids=%s urls=%s",
            invalid_ids,
            invalid_urls,
        )

        draft = _draft_report(
            analysis=analysis_data,
            sources=sources,
            language=language,
            user_query=user_query,
            organized_findings=grouped_findings,
            registry=registry,
            validation_feedback={
                "invalid_source_ids": invalid_ids,
                "invalid_urls": invalid_urls,
                "allowed_source_ids": sorted(available_ids),
                "allowed_urls": sorted(available_urls),
                "instruction": (
                    "Remove every unsupported source id or URL. Cite only ids "
                    "from the allowed list. If no allowed source supports a "
                    "claim, qualify or remove the claim."
                ),
            },
        )

        invalid_ids = _find_unsupported_source_ids(
            draft,
            available_ids,
            available_urls,
        )
        invalid_urls = _find_unsupported_urls(draft, available_urls)

    if invalid_ids:
        logger.error(
            "Draft still cites unsupported source ids after retry: %s",
            ", ".join(invalid_ids),
        )
        raise ValueError(
            "The draft still contains source ids that were not supplied "
            "after retry: " + ", ".join(invalid_ids)
        )

    if invalid_urls:
        logger.error(
            "Draft still cites unsupported source URLs after retry: %s",
            ", ".join(invalid_urls),
        )
        raise ValueError(
            "The draft still contains source URLs that were not supplied "
            "after retry: " + ", ".join(invalid_urls)
        )

    sections = _draft_to_sections(draft)
    sections = _urls_to_source_ids(sections, registry)

    factual_validation = validate_factual_support(
        title=draft.title,
        introduction=draft.introduction,
        sections=sections,
        analysis=analysis_data,
        registry=registry,
        language=language,
    )

    used_ids = sorted(
        {
            source_id
            for section in sections
            for paragraph in section.get("paragraphs", [])
            for source_id in paragraph.get("source_ids", [])
        }
    )
    # Only cite sources that actually appear in the report body.
    bibliography = [source for source in registry if str(source["id"]) in used_ids]

    report = active_tools.generate_report(
        title=draft.title,
        introduction=draft.introduction,
        sections=sections,
        conclusion=draft.conclusion,
        registry=bibliography,
        language=language,
    )

    structure_validation = active_tools.validate_report(report, language=language)
    citation_validation = active_tools.validate_citations(report, registry)
    unused_ids = [
        str(source["id"]) for source in registry if str(source["id"]) not in used_ids
    ]

    result: dict[str, Any] = {
        "query": user_query or analysis_data.get("research_question", ""),
        "language": language,
        "report": report,
        "registry": registry,
        "validation": {
            "valid": (
                structure_validation["valid"]
                and citation_validation["valid"]
                and factual_validation.get("valid") is not False
                and factual_validation.get("scope_alignment", True)
            ),
            "structure": structure_validation,
            "citations": citation_validation,
            "factual": factual_validation,
            "used_source_ids": used_ids,
            "unused_source_ids": unused_ids,
        },
        "export_path": None,
    }

    if output_format is not None:
        selected_format = output_format.strip().lower().lstrip(".")
        if selected_format not in {"markdown", "md", "pdf"}:
            raise ValueError("output_format must be 'markdown', 'md', or 'pdf'.")

        extension = ".pdf" if selected_format == "pdf" else ".md"
        export_filename = filename or f"research_report{extension}"
        if not export_filename.lower().endswith(extension):
            raise ValueError(
                f"A {selected_format} filename must end with '{extension}'."
            )

        result["export_path"] = active_tools.export_report(
            report=report,
            output_format="pdf" if selected_format == "pdf" else "markdown",
            filename=export_filename,
            output_dir=output_dir,
        )

    return result


def writer_agent(
    analysis: dict[str, Any] | BaseModel,
    sources: list[dict[str, Any]],
    language: str = "en",
    user_query: str | None = None,
    output_format: Literal["markdown", "md", "pdf"] | None = "markdown",
    filename: str | None = None,
    output_dir: str = "reports",
) -> dict[str, Any]:
    """Public agent entry point; delegates to the report-generation pipeline."""
    return generate_report(
        analysis=analysis,
        sources=sources,
        language=language,
        user_query=user_query,
        output_format=output_format,
        filename=filename,
        output_dir=output_dir,
    )
