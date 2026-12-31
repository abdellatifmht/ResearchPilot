import unittest
from types import SimpleNamespace
from unittest.mock import patch

from researchpilot.agents import analyst
from researchpilot.agents.analyst import analyze_sources
from researchpilot.schemas import (
    AnalysisReport,
    AtomicFact,
    SourceSummary,
)
from researchpilot.tools.analysis import normalize_report_sources, prepare_sources
from researchpilot.tools.citations import build_source_registry
from researchpilot.tools.research import tavily_tools

SOURCES = [
    {"id": "S1", "url": "https://example.com/a", "title": "A"},
]
PAGES = [
    {"url": "https://example.com/a", "raw_content": "The series has five episodes."}
]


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
                tavily_tools,
                "extract_page_content",
                return_value={"results": PAGES},
            ),
            patch.object(
                analyst,
                "get_structured_model",
                return_value=SimpleNamespace(
                    invoke=lambda messages, *, timeout: _report()
                ),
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
                tavily_tools,
                "extract_page_content",
                return_value={"results": PAGES},
            ),
            patch.object(
                analyst,
                "get_structured_model",
                return_value=SimpleNamespace(
                    invoke=lambda messages, *, timeout: report
                ),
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
                tavily_tools,
                "extract_page_content",
                return_value={"results": PAGES},
            ),
            patch.object(
                analyst,
                "get_structured_model",
                return_value=SimpleNamespace(
                    invoke=lambda messages, *, timeout: report
                ),
            ),
            self.assertRaisesRegex(ValueError, "invalid or unsourced"),
        ):
            analyze_sources(SOURCES, language="en")

    def test_mismatched_summary_id_is_not_silently_reassigned(self):
        report = _report()
        report.source_summaries[0].source_id = "S99"
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            normalize_report_sources(report, build_source_registry(SOURCES))

    def test_unread_source_is_rejected_even_if_in_search_results(self):
        other = "https://example.com/b"
        with (
            patch.object(
                tavily_tools, "extract_page_content", return_value={"results": PAGES}
            ),
            patch.object(analyst, "get_structured_model") as model,
            self.assertRaisesRegex(ValueError, "invalid or unsourced"),
        ):
            model.return_value.invoke.return_value = _report(source_url=other)
            analyze_sources([*SOURCES, {"url": other}])

    def test_conflicting_ids_and_urls_are_rejected(self):
        registry = build_source_registry([*SOURCES, {"url": "https://example.com/b"}])
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            normalize_report_sources(_report(source_ids=["S2"]), registry)

    def test_content_includes_stable_source_ids(self) -> None:
        with patch.object(
            tavily_tools, "extract_page_content", return_value={"results": PAGES}
        ):
            content, _ = prepare_sources(SOURCES)

        self.assertIn("SOURCE ID: S1", content)
        self.assertIn("SOURCE URL: https://example.com/a", content)


if __name__ == "__main__":
    unittest.main()
