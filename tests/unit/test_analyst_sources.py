import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("GEMINI_API_KEY", "test-key")

from researchpilot.agents import analyst
from researchpilot.agents.analyst import (
    AnalysisReport,
    AtomicFact,
    SourceSummary,
    analyze_sources,
)

SOURCES = [
    {"id": "S1", "url": "https://example.com/a", "title": "A"},
]
PAGES = [{"url": "https://example.com/a", "content": "The series has five episodes."}]


def _report(
    source_url: str = "https://example.com/a",
    source_urls: list[str] | None = None,
    source_ids: list[str] | None = None,
) -> AnalysisReport:
    return AnalysisReport(
        source_summaries=[
            SourceSummary(
                source_url=source_url,
                summary="A summary.",
            )
        ],
        atomic_facts=[
            AtomicFact(
                statement="The series has five episodes.",
                category="Series",
                source_urls=source_urls if source_urls is not None else [source_url],
                source_ids=source_ids or [],
                evidence="The source states the series has five episodes.",
                confidence="high",
            )
        ],
        contradictions=[],
    )


class AnalystSourceIdTests(unittest.TestCase):
    def test_facts_receive_registry_source_ids(self) -> None:
        with (
            patch.object(
                analyst.source_tools,
                "fetch_pages",
                return_value=PAGES,
            ),
            patch.object(
                analyst,
                "structured_llm",
                SimpleNamespace(invoke=lambda messages: _report()),
            ),
        ):
            result = analyze_sources(SOURCES, language="en")

        self.assertEqual(result.atomic_facts[0].source_ids, ["S1"])
        self.assertEqual(result.source_summaries[0].source_id, "S1")
        self.assertEqual(result.atomic_facts[0].confidence, "high")

    def test_source_ids_only_fills_source_urls(self) -> None:
        report = _report(source_urls=[], source_ids=["S1"])

        with (
            patch.object(
                analyst.source_tools,
                "fetch_pages",
                return_value=PAGES,
            ),
            patch.object(
                analyst,
                "structured_llm",
                SimpleNamespace(invoke=lambda messages: report),
            ),
        ):
            result = analyze_sources(SOURCES, language="en")

        self.assertEqual(result.atomic_facts[0].source_ids, ["S1"])
        self.assertEqual(
            result.atomic_facts[0].source_urls,
            ["https://example.com/a"],
        )

    def test_unknown_source_url_is_rejected(self) -> None:
        report = _report(source_url="https://unknown.example/x")

        with (
            patch.object(
                analyst.source_tools,
                "fetch_pages",
                return_value=PAGES,
            ),
            patch.object(
                analyst,
                "structured_llm",
                SimpleNamespace(invoke=lambda messages: report),
            ),
            self.assertRaisesRegex(ValueError, "invalid or unsourced"),
        ):
            analyze_sources(SOURCES, language="en")

    def test_content_includes_stable_source_ids(self) -> None:
        content = analyst._content_for_analysis(
            PAGES,
            analyst.build_source_registry(SOURCES),
        )

        self.assertIn("SOURCE ID: S1", content)
        self.assertIn("SOURCE URL: https://example.com/a", content)


if __name__ == "__main__":
    unittest.main()
