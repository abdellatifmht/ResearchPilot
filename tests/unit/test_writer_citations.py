import unittest
from typing import Any
from unittest.mock import patch

from researchpilot.agents import writer
from researchpilot.agents.writer import (
    ReportDraft,
    ReportParagraph,
    ReportSection,
    _find_unsupported_urls,
    _urls_to_source_ids,
)

SOURCES = [{"id": "S1", "url": "https://example.com/a", "title": "A"}]
ANALYSIS = {"research_question": "Q", "atomic_facts": []}


def _draft(url: str) -> ReportDraft:
    return ReportDraft(
        title="T",
        introduction="I",
        sections=[
            ReportSection(
                heading="H",
                paragraphs=[ReportParagraph(text="Claim.", source_urls=[url])],
            )
        ],
        conclusion="C",
    )


def _draft_ids(*source_ids: str) -> ReportDraft:
    return ReportDraft(
        title="T",
        introduction="I",
        sections=[
            ReportSection(
                heading="H",
                paragraphs=[
                    ReportParagraph(text="Claim.", source_ids=list(source_ids))
                ],
            )
        ],
        conclusion="C",
    )


class GenerateReportCitationTests(unittest.TestCase):
    def test_valid_draft_does_not_retry(self) -> None:
        with patch.object(
            writer,
            "_draft_report",
            return_value=_draft("https://example.com/a"),
        ) as draft_report:
            result = writer.generate_report(
                ANALYSIS,
                SOURCES,
                output_format=None,
            )

        self.assertEqual(draft_report.call_count, 1)
        self.assertTrue(result["validation"]["citations"]["valid"])
        self.assertIn("[1]", result["report"])

    def test_unsupported_url_triggers_single_retry(self) -> None:
        calls: list[dict[str, Any]] = []

        def fake_draft(**kwargs: Any) -> ReportDraft:
            calls.append(kwargs)
            return _draft(
                "https://unknown.example/x"
                if len(calls) == 1
                else "https://example.com/a"
            )

        with patch.object(writer, "_draft_report", side_effect=fake_draft):
            result = writer.generate_report(
                ANALYSIS,
                SOURCES,
                output_format=None,
            )

        self.assertEqual(len(calls), 2)
        feedback = calls[1]["validation_feedback"]
        self.assertEqual(
            feedback["invalid_urls"],
            ["https://unknown.example/x"],
        )
        self.assertEqual(
            feedback["allowed_urls"],
            ["https://example.com/a"],
        )
        self.assertTrue(result["validation"]["citations"]["valid"])

    def test_unsupported_url_after_retry_raises(self) -> None:
        with (
            patch.object(
                writer,
                "_draft_report",
                side_effect=[
                    _draft("https://unknown.example/x"),
                    _draft("https://unknown.example/y"),
                ],
            ) as draft_report,
            self.assertRaisesRegex(ValueError, "after retry"),
        ):
            writer.generate_report(
                ANALYSIS,
                SOURCES,
                output_format=None,
            )

        self.assertEqual(draft_report.call_count, 2)

    def test_valid_source_ids_do_not_retry(self) -> None:
        with patch.object(
            writer,
            "_draft_report",
            return_value=_draft_ids("S1"),
        ) as draft_report:
            result = writer.generate_report(
                ANALYSIS,
                SOURCES,
                output_format=None,
            )

        self.assertEqual(draft_report.call_count, 1)
        self.assertTrue(result["validation"]["citations"]["valid"])
        self.assertEqual(result["validation"]["used_source_ids"], ["S1"])
        self.assertIsNone(result["validation"]["factual"]["valid"])
        self.assertFalse(result["validation"]["valid"])
        self.assertIn("Unverified report", result["report"])

    def test_unknown_source_id_triggers_retry_with_feedback(self) -> None:
        calls: list[dict[str, Any]] = []

        def fake_draft(**kwargs: Any) -> ReportDraft:
            calls.append(kwargs)
            return _draft_ids("S99" if len(calls) == 1 else "S1")

        with patch.object(writer, "_draft_report", side_effect=fake_draft):
            result = writer.generate_report(
                ANALYSIS,
                SOURCES,
                output_format=None,
            )

        self.assertEqual(len(calls), 2)
        feedback = calls[1]["validation_feedback"]
        self.assertEqual(feedback["invalid_source_ids"], ["S99"])
        self.assertEqual(feedback["allowed_source_ids"], ["S1"])
        self.assertTrue(result["validation"]["citations"]["valid"])

    def test_unknown_source_id_after_retry_raises(self) -> None:
        with (
            patch.object(
                writer,
                "_draft_report",
                side_effect=[_draft_ids("S99"), _draft_ids("S98")],
            ) as draft_report,
            self.assertRaisesRegex(ValueError, "source ids"),
        ):
            writer.generate_report(
                ANALYSIS,
                SOURCES,
                output_format=None,
            )

        self.assertEqual(draft_report.call_count, 2)

    def test_bibliography_only_lists_cited_sources(self) -> None:
        sources = [
            {"id": "S1", "url": "https://example.com/a", "title": "A"},
            {"id": "S2", "url": "https://example.com/b", "title": "B"},
        ]

        with patch.object(
            writer,
            "_draft_report",
            return_value=_draft_ids("S1"),
        ):
            result = writer.generate_report(
                ANALYSIS,
                sources,
                output_format=None,
            )

        self.assertIn("https://example.com/a", result["report"])
        self.assertNotIn("https://example.com/b", result["report"])
        self.assertEqual(result["validation"]["unused_source_ids"], ["S2"])

    def test_factual_validation_can_invalidate_the_report(self) -> None:
        analysis = {
            "research_question": "Q",
            "atomic_facts": [
                {
                    "statement": "Claim.",
                    "category": "H",
                    "source_urls": ["https://example.com/a"],
                    "source_ids": ["S1"],
                    "evidence": "Evidence.",
                    "confidence": "high",
                }
            ],
        }
        factual = {
            "valid": False,
            "checked_claims": 1,
            "unsupported_claims": [
                {
                    "claim_index": 0,
                    "text": "Claim.",
                    "source_ids": ["S1"],
                    "reason": "Evidence does not support the claim.",
                }
            ],
            "scope_alignment": True,
            "message": "1 claim(s) lack explicit evidence support.",
        }

        with (
            patch.object(
                writer,
                "_draft_report",
                return_value=_draft_ids("S1"),
            ),
            patch.object(
                writer,
                "validate_factual_support",
                return_value=factual,
            ),
        ):
            result = writer.generate_report(
                analysis,
                SOURCES,
                output_format=None,
            )

        self.assertFalse(result["validation"]["valid"])
        self.assertFalse(result["validation"]["factual"]["valid"])
        self.assertEqual(
            len(result["validation"]["factual"]["unsupported_claims"]),
            1,
        )

    def test_unavailable_validator_never_certifies_report(self):
        with (
            patch.object(
                writer, "_draft_report", return_value=_draft_ids("S1")
            ) as draft,
            patch.object(
                writer,
                "validate_factual_support",
                return_value={"valid": None, "scope_alignment": True},
            ),
        ):
            result = writer.generate_report(
                ANALYSIS, SOURCES, output_format=None, language="fr"
            )
        self.assertFalse(result["validation"]["valid"])
        self.assertIn("Rapport non vérifié", result["report"])
        draft.assert_called_once()

    def test_single_retry_budget_for_bad_reference_then_unsupported_claim(self):
        with (
            patch.object(
                writer,
                "_draft_report",
                side_effect=[_draft_ids("S99"), _draft_ids("S1")],
            ) as draft,
            patch.object(
                writer, "validate_factual_support", return_value={"valid": False}
            ),
        ):
            result = writer.generate_report(ANALYSIS, SOURCES, output_format=None)
        self.assertFalse(result["validation"]["valid"])
        self.assertEqual(draft.call_count, 2)

    def test_scope_misalignment_invalidates_the_report(self) -> None:
        factual = {
            "valid": True,
            "checked_claims": 0,
            "unsupported_claims": [],
            "scope_alignment": False,
            "scope_comment": "The title overstates the evidence.",
            "message": "",
        }

        with (
            patch.object(
                writer,
                "_draft_report",
                return_value=_draft_ids("S1"),
            ),
            patch.object(
                writer,
                "validate_factual_support",
                return_value=factual,
            ),
        ):
            result = writer.generate_report(
                ANALYSIS,
                SOURCES,
                output_format=None,
            )

        self.assertFalse(result["validation"]["valid"])


class CitationHelperTests(unittest.TestCase):
    def test_find_unsupported_urls_ignores_surrounding_whitespace(self) -> None:
        draft = _draft("  https://example.com/a  ")
        self.assertEqual(_find_unsupported_urls(draft, {"https://example.com/a"}), [])

    def test_urls_to_source_ids_uses_registry_ids(self) -> None:
        sections = [
            {
                "heading": "H",
                "paragraphs": [
                    {
                        "text": "T",
                        "source_ids": ["https://example.com/a"],
                    }
                ],
            }
        ]
        registry = [{"id": "S1", "url": "https://example.com/a"}]

        converted = _urls_to_source_ids(sections, registry)

        self.assertEqual(
            converted[0]["paragraphs"][0]["source_ids"],
            ["S1"],
        )

    def test_urls_to_source_ids_rejects_unknown_urls(self) -> None:
        sections = [
            {
                "heading": "H",
                "paragraphs": [
                    {"text": "T", "source_ids": ["https://unknown.example/x"]}
                ],
            }
        ]

        with self.assertRaisesRegex(ValueError, "Unknown source URLs"):
            _urls_to_source_ids(sections, [])


if __name__ == "__main__":
    unittest.main()
