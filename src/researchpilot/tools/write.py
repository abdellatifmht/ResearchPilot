"""Markdown rendering, citation checks and report export."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from researchpilot.languages import LANGUAGES, normalize_language
from researchpilot.schemas import ReportDraft
from researchpilot.tools.citations import (
    author_text,
    build_source_registry,
    published_date,
    reference_numbers,
)

__all__ = ["ReportWritingTools"]


CITATION_PATTERN = re.compile(r"\[(\d+)\]")
HEADING_PATTERN = re.compile(r"^#{1,6}\s+(.+?)\s*$", re.MULTILINE)

_LABELS = {
    "fr": {
        "title": "Rapport de recherche",
        "section": "Section",
        "no_content": "_Aucun contenu fourni._",
        "no_source": "_Aucune source fournie._",
        "untitled": "Source sans titre",
    },
    "en": {
        "title": "Research Report",
        "section": "Section",
        "no_content": "_No content provided._",
        "no_source": "_No source provided._",
        "untitled": "Untitled source",
    },
}


class ReportWritingTools:
    """Generate, validate, and export cited Markdown reports."""

    def __init__(
        self,
        output_dir: str = "reports",
        language: str = "fr",
    ) -> None:
        self.output_dir = output_dir
        self.language = normalize_language(language)

    build_citation_registry = staticmethod(build_source_registry)

    @staticmethod
    def organize_findings(
        findings: list[dict[str, Any]],
    ) -> dict[str, list[dict[str, Any]]]:
        """Group findings into thematic sections for a report.

        Each finding may contain: statement/claim, summary, category/theme,
        status, and source_ids. Findings without a category are grouped under
        "General". The returned mapping preserves the input order inside each
        theme; use its keys as section headings when calling generate_report.
        """
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)

        for finding in findings:
            if not isinstance(finding, dict):
                continue
            category = str(
                finding.get("category") or finding.get("theme") or "General"
            ).strip()
            groups[category or "General"].append(finding)

        return dict(groups)

    def finalize_report(
        self,
        draft: ReportDraft,
        sections: list[dict[str, Any]],
        registry: list[dict[str, Any]],
        factual_validation: dict[str, Any],
        query: str,
        filename: str | None,
    ) -> dict[str, Any]:
        """Render, verify and optionally save the final draft."""
        language = self.language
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

        report = self.generate_report(
            title=draft.title,
            introduction=draft.introduction,
            sections=sections,
            conclusion=draft.conclusion,
            registry=bibliography,
            language=language,
        )

        structure_validation = self.validate_report(report, language=language)
        citation_validation = self.validate_citations(report, bibliography)
        unused_ids = [
            str(source["id"])
            for source in registry
            if str(source["id"]) not in used_ids
        ]

        result: dict[str, Any] = {
            "query": query,
            "language": language,
            "report": report,
            "registry": registry,
            "validation": {
                "valid": (
                    structure_validation["valid"]
                    and citation_validation["valid"]
                    and factual_validation.get("valid") is True
                    and factual_validation.get("scope_alignment") is True
                ),
                "structure": structure_validation,
                "citations": citation_validation,
                "factual": factual_validation,
                "used_source_ids": used_ids,
                "unused_source_ids": unused_ids,
            },
            "export_path": None,
        }

        if not result["validation"]["valid"]:
            warning = LANGUAGES[language].warning
            result["report"] = f"> **{warning}**\n\n{report}"

        if filename is not None:
            result["export_path"] = self.export_markdown(
                report=result["report"],
                filename=filename,
            )

        return result

    def generate_report(
        self,
        title: str,
        introduction: str,
        sections: list[dict[str, Any]],
        conclusion: str,
        sources: list[dict[str, Any]] | None = None,
        registry: list[dict[str, Any]] | None = None,
        language: str | None = None,
    ) -> str:
        """Generate a structured Markdown report with numbered citations.

        The report always contains a title, an introduction, thematic sections,
        a conclusion, and a references list.

        Each section accepts:
        - heading: thematic heading.
        - content: a string, or paragraphs: a list of strings/mappings.
        - source_ids: optional sources cited at the end of the section.

        A paragraph may be a string or a mapping such as
        {"text": "Claim...", "source_ids": ["S1", "S2"]}. Paragraph-level
        citations take precedence over section-level citations. Citations can
        be numbers, source ids, or URLs and are rendered as [1], [2].

        Prefer passing the output of build_source_registry as registry. When
        registry is omitted, it is built automatically from sources. When both
        are omitted, the report has no references.
        """
        registry = registry or self.build_citation_registry(sources or [])
        labels = self._labels(language or self.language)
        lines = [
            f"# {title.strip() or labels['title']}",
            "",
            f"## {labels['introduction']}",
            "",
            introduction.strip() or labels["no_content"],
            "",
        ]

        for index, section in enumerate(sections, start=1):
            if not isinstance(section, dict):
                continue
            heading = str(
                section.get("heading")
                or section.get("title")
                or f"{labels['section']} {index}"
            ).strip()
            lines.extend([f"## {heading}", ""])
            paragraphs = self._section_paragraphs(
                section,
                registry,
                labels["no_content"],
            )
            lines.extend(["\n\n".join(paragraphs), ""])

        lines.extend(
            [
                f"## {labels['conclusion']}",
                "",
                conclusion.strip() or labels["no_content"],
                "",
                f"## {labels['references']}",
                "",
            ]
        )

        ordered = sorted(
            (
                source
                for source in registry
                if isinstance(source, dict)
                and str(source.get("reference", "")).isdigit()
            ),
            key=lambda source: int(source["reference"]),
        )
        if ordered:
            lines.extend(self._reference_line(source, labels) for source in ordered)
        else:
            lines.append(labels["no_source"])

        return "\n".join(lines).rstrip() + "\n"

    def _section_paragraphs(
        self,
        section: dict[str, Any],
        registry: list[dict[str, Any]],
        no_content: str,
    ) -> list[str]:
        """Render one section's paragraphs and apply citation markers."""
        raw_paragraphs = section.get("paragraphs")
        if isinstance(raw_paragraphs, (list, tuple)) and raw_paragraphs:
            items = [
                self._paragraph_text_and_references(item) for item in raw_paragraphs
            ]
        else:
            content = str(section.get("content") or "").strip()
            chunks = [
                chunk.strip()
                for chunk in re.split(r"\n\s*\n", content)
                if chunk.strip()
            ]
            items = [(chunk, None) for chunk in chunks]

        section_references = self._references(section)

        if not items:
            return [no_content]

        paragraphs: list[str] = []
        last_index = len(items) - 1
        for index, (text, references) in enumerate(items):
            if references is None and index == last_index:
                references = section_references
            if references:
                text = self.insert_citations(text, references, registry)
            paragraphs.append(text)

        return paragraphs

    @staticmethod
    def _paragraph_text_and_references(item: Any) -> tuple[str, list[Any] | None]:
        """Read a paragraph expressed either as text or as a structured mapping."""
        if isinstance(item, dict):
            text = (
                item.get("text") or item.get("content") or item.get("paragraph") or ""
            )
            return str(text), ReportWritingTools._references(item)
        return str(item), None

    def insert_citations(
        self,
        text: str,
        references: list[int | str],
        registry: list[dict[str, Any]],
    ) -> str:
        """Insert [1], [2] citation markers at the end of a passage.

        References can be registry numbers, source ids (for example "S3"),
        URLs, or markers such as "[2]". Markers already present in the passage
        are not duplicated. Markers are placed before the final punctuation.
        """
        numbers = reference_numbers(references, registry)
        existing = {int(number) for number in CITATION_PATTERN.findall(text)}
        missing = [number for number in numbers if number not in existing]
        if not missing:
            return text

        markers = "".join(f"[{number}]" for number in missing)
        return self._append_markers(text, markers)

    def validate_citations(
        self,
        report: str,
        registry: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Check that in-text citation markers match the citation registry.

        Reference-list lines such as "[1] Title. URL" are ignored so that
        unused_references reflects sources never cited in the report body. This
        does not verify that a source actually supports the adjacent claim.
        """
        # The renderer accepts a language override independent of self.language.
        lines = report.splitlines()
        headings = {f"## {labels.references}" for labels in LANGUAGES.values()}
        for index in range(len(lines) - 1, -1, -1):
            if lines[index].strip() in headings:
                lines = lines[:index]
                break
        body = "\n".join(lines)
        matches = CITATION_PATTERN.findall(body)
        used_numbers = sorted({int(number) for number in matches})
        known_numbers = {
            int(source["reference"])
            for source in registry
            if isinstance(source, dict) and str(source.get("reference", "")).isdigit()
        }

        unknown = sorted(set(used_numbers) - known_numbers)
        unused = sorted(known_numbers - set(used_numbers))

        return {
            "valid": not unknown,
            "used_references": used_numbers,
            "unknown_references": unknown,
            "unused_references": unused,
            "citation_count": len(matches),
            "message": (
                "All citations exist in the registry."
                if not unknown
                else f"Unknown citation numbers: {unknown}"
            ),
        }

    def _reference_line(
        self,
        source: dict[str, Any],
        labels: dict[str, str],
    ) -> str:
        """Format one registry entry as a readable Markdown reference."""
        reference = int(source["reference"])
        title = str(source.get("title") or labels["untitled"]).strip()
        url = str(source.get("url") or "").strip()
        author = author_text(source)
        publisher = str(source.get("publisher") or "").strip()
        date = published_date(source)

        segments: list[str] = []
        if author:
            segments.append(author.rstrip("."))
        segments.append(f"*{title.rstrip('.')}*")
        if publisher:
            segments.append(f"{publisher.rstrip('.')}")

        line = ". ".join(segments)
        if date:
            line = f"{line}, {date}"
        if url:
            return f"[{reference}] {line}. {url}"
        return f"[{reference}] {line}."

    @staticmethod
    def _references(item: dict[str, Any]) -> list[Any] | None:
        """Normalize a single reference or a collection of references."""
        value = next(
            (
                item[key]
                for key in ("source_ids", "sources", "references", "citations")
                if key in item
            ),
            None,
        )
        if value is None:
            return None
        if isinstance(value, bool):
            raise TypeError("Citation references must be numbers, source ids, or URLs.")
        if isinstance(value, (str, int)):
            return [value]
        if isinstance(value, (list, tuple, set)):
            references: list[Any] = []
            for reference in value:
                if isinstance(reference, dict):
                    candidate = (
                        reference.get("id")
                        or reference.get("url")
                        or reference.get("reference")
                        or reference.get("citation")
                    )
                    if candidate is not None:
                        references.append(candidate)
                elif isinstance(reference, (str, int)) and not isinstance(
                    reference, bool
                ):
                    references.append(reference)
            return references
        raise ValueError("Citation references must be a number, source id, or URL.")

    @staticmethod
    def _append_markers(text: str, markers: str) -> str:
        """Append markers before the final punctuation, preserving whitespace."""
        if not text:
            return text

        stripped = text.rstrip()
        trailing = text[len(stripped) :]
        match = re.search(r"[.!?…]+[\"'”’)]*$", stripped)
        if match:
            body = stripped[: match.start()].rstrip()
            punctuation = stripped[match.start() :]
            return f"{body} {markers}{punctuation}{trailing}"
        return f"{stripped} {markers}{trailing}"

    def validate_report(
        self,
        report: str,
        required_sections: list[str] | None = None,
        language: str | None = None,
    ) -> dict[str, Any]:
        """Validate the basic structure of a generated Markdown report.

        By default, checks for a title, Introduction, Conclusion, and References
        (or their French equivalents when language starts with "fr").
        """
        labels = self._labels(language or self.language)
        if required_sections is None:
            required_sections = [
                labels["introduction"],
                labels["conclusion"],
                labels["references"],
            ]

        headings = HEADING_PATTERN.findall(report)
        missing_sections = [
            section
            for section in required_sections
            if not any(section.casefold() in heading.casefold() for heading in headings)
        ]

        has_title = bool(re.search(r"^#\s+\S", report, flags=re.MULTILINE))
        valid = bool(report.strip()) and has_title and not missing_sections

        return {
            "valid": valid,
            "has_title": has_title,
            "headings": headings,
            "missing_sections": missing_sections,
            "word_count": len(re.findall(r"\b[\w'-]+\b", report)),
            "character_count": len(report),
        }

    def export_markdown(
        self,
        report: str,
        filename: str = "research_report.md",
        output_dir: str | None = None,
    ) -> str:
        """Save a Markdown report as a UTF-8 file and return its path."""
        if not report.strip():
            raise ValueError("report cannot be empty")

        safe_name = self.validate_filename(filename, ".md")
        base = Path(output_dir or self.output_dir).expanduser().resolve()
        base.mkdir(parents=True, exist_ok=True)
        destination = (base / safe_name).resolve()

        if destination.parent != base:
            raise ValueError("Invalid output path")

        destination.write_text(report, encoding="utf-8")
        return str(destination)

    @staticmethod
    def validate_filename(filename: str, suffix: str) -> str:
        """Reject paths and wrong extensions for generated files."""
        name = Path(filename).name
        if name != filename or Path(name).suffix.lower() != suffix:
            raise ValueError(f"filename must be a simple filename ending in {suffix}")
        return name

    @staticmethod
    def _labels(language: str) -> dict[str, str]:
        """Return localized report labels, falling back to English."""
        code = normalize_language(language)
        labels = LANGUAGES[code]
        return {
            **_LABELS.get(code, _LABELS["en"]),
            "introduction": labels.introduction,
            "conclusion": labels.conclusion,
            "references": labels.references,
        }
