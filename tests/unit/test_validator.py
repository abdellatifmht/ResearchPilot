import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("GEMINI_API_KEY", "test-key")

from researchpilot.agents import validator
from researchpilot.agents.validator import (
    ClaimAssessment,
    FactualValidationReport,
    validate_factual_support,
)

REGISTRY = [{"id": "S1", "url": "https://example.com/a", "title": "A"}]
ANALYSIS = {
    "atomic_facts": [
        {
            "statement": "The series has five episodes.",
            "evidence": "The source states the series has five episodes.",
            "source_ids": ["S1"],
            "source_urls": ["https://example.com/a"],
            "category": "Series",
            "confidence": "high",
        }
    ]
}
SECTIONS = [
    {
        "heading": "Series",
        "paragraphs": [
            {
                "text": "The series has five episodes.",
                "source_ids": ["S1"],
            }
        ],
    }
]


class FactualValidationTests(unittest.TestCase):
    def test_missing_evidence_skips_validation(self) -> None:
        result = validate_factual_support(
            title="T",
            introduction="I",
            sections=SECTIONS,
            analysis={},
            registry=REGISTRY,
        )

        self.assertIsNone(result["valid"])
        self.assertEqual(result["checked_claims"], 0)

    def test_unsupported_claim_is_reported(self) -> None:
        response = FactualValidationReport(
            assessments=[
                ClaimAssessment(
                    claim_index=0,
                    supported=False,
                    reason="The evidence does not confirm the episode count.",
                )
            ]
        )

        with patch.object(
            validator,
            "structured_llm",
            SimpleNamespace(invoke=lambda messages: response),
        ):
            result = validate_factual_support(
                title="T",
                introduction="I",
                sections=SECTIONS,
                analysis=ANALYSIS,
                registry=REGISTRY,
            )

        self.assertFalse(result["valid"])
        self.assertEqual(len(result["unsupported_claims"]), 1)
        self.assertIn("episode count", result["unsupported_claims"][0]["reason"])

    def test_supported_claim_passes(self) -> None:
        response = FactualValidationReport(
            assessments=[
                ClaimAssessment(
                    claim_index=0,
                    supported=True,
                    reason="Explicitly confirmed.",
                )
            ]
        )

        with patch.object(
            validator,
            "structured_llm",
            SimpleNamespace(invoke=lambda messages: response),
        ):
            result = validate_factual_support(
                title="T",
                introduction="I",
                sections=SECTIONS,
                analysis=ANALYSIS,
                registry=REGISTRY,
            )

        self.assertTrue(result["valid"])
        self.assertEqual(result["unsupported_claims"], [])

    def test_unassessed_claim_is_treated_as_unsupported(self) -> None:
        response = FactualValidationReport(assessments=[])

        with patch.object(
            validator,
            "structured_llm",
            SimpleNamespace(invoke=lambda messages: response),
        ):
            result = validate_factual_support(
                title="T",
                introduction="I",
                sections=SECTIONS,
                analysis=ANALYSIS,
                registry=REGISTRY,
            )

        self.assertFalse(result["valid"])
        self.assertIn(
            "did not assess",
            result["unsupported_claims"][0]["reason"],
        )

    def test_uncited_claim_is_reported(self) -> None:
        sections = [
            {
                "heading": "Series",
                "paragraphs": [{"text": "An uncited claim."}],
            }
        ]

        result = validate_factual_support(
            title="T",
            introduction="I",
            sections=sections,
            analysis=ANALYSIS,
            registry=REGISTRY,
        )

        self.assertFalse(result["valid"])
        self.assertIn(
            "No source id",
            result["unsupported_claims"][0]["reason"],
        )

    def test_scope_alignment_is_reported(self) -> None:
        response = FactualValidationReport(
            assessments=[ClaimAssessment(claim_index=0, supported=True)],
            scope_alignment=False,
            scope_comment="The title claims a ranking without criteria.",
        )

        with patch.object(
            validator,
            "structured_llm",
            SimpleNamespace(invoke=lambda messages: response),
        ):
            result = validate_factual_support(
                title="Best series",
                introduction="I",
                sections=SECTIONS,
                analysis=ANALYSIS,
                registry=REGISTRY,
            )

        self.assertFalse(result["scope_alignment"])
        self.assertIn("ranking", result["scope_comment"])

    def test_validator_failure_does_not_crash_pipeline(self) -> None:
        def fail(messages):
            raise RuntimeError("validator unavailable")

        with (
            patch.object(
                validator,
                "structured_llm",
                SimpleNamespace(invoke=fail),
            ),
            patch.object(validator.logger, "exception"),
        ):
            result = validate_factual_support(
                title="T",
                introduction="I",
                sections=SECTIONS,
                analysis=ANALYSIS,
                registry=REGISTRY,
            )

        self.assertIsNone(result["valid"])
        self.assertIn("could not be completed", result["message"])


if __name__ == "__main__":
    unittest.main()
