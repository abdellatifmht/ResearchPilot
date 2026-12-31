import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from researchpilot.agents import validator
from researchpilot.agents.validator import validate_factual_support
from researchpilot.schemas import (
    ClaimAssessment,
    FactualValidationReport,
)
from researchpilot.utils.resilience import DeadlineExceeded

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
    def test_language_is_enforced_for_every_model_explanation(self):
        with patch.object(validator, "get_structured_model") as model:
            model.return_value.invoke.return_value = {
                "assessments": [
                    {
                        "claim_index": 0,
                        "supported": False,
                        "reason": "Chiffre non confirmé.",
                    }
                ],
                "scope_alignment": False,
                "scope_comment": "Le titre est trop général.",
            }
            result = validate_factual_support(
                "Titre",
                "Texte",
                SECTIONS,
                ANALYSIS,
                REGISTRY,
                "fr-CA",
                question="Combien ?",
            )
        system, request = model.return_value.invoke.call_args.args[0]
        self.assertIn("scope_comment and every reason in French", system.content)
        self.assertEqual(json.loads(request.content)["language"], "fr")
        self.assertEqual(json.loads(request.content)["question"], "Combien ?")
        self.assertIn("à vérifier", result["message"])
        self.assertEqual(result["scope_comment"], "Le titre est trop général.")
        self.assertEqual(
            result["unsupported_claims"][0]["reason"], "Chiffre non confirmé."
        )

    def test_french_fallback_survives_provider_outage(self):
        with (
            patch.object(
                validator, "get_structured_model", side_effect=TimeoutError("secret")
            ),
            self.assertLogs(validator.logger, level="WARNING"),
        ):
            result = validate_factual_support(
                "Titre", "Texte", SECTIONS, ANALYSIS, REGISTRY, "fr"
            )
        self.assertIsNone(result["valid"])
        self.assertIn("vérification", result["message"])
        self.assertNotIn("secret", result["message"])

    def test_scope_is_unknown_when_not_assessed(self):
        with patch.object(validator, "get_structured_model") as model:
            model.return_value.invoke.return_value = {
                "assessments": [{"claim_index": 0, "supported": True}]
            }
            result = validate_factual_support(
                "Title", "Text", SECTIONS, ANALYSIS, REGISTRY
            )
        self.assertIsNone(result["scope_alignment"])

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
            "get_structured_model",
            return_value=SimpleNamespace(invoke=lambda messages, *, timeout: response),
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
            "get_structured_model",
            return_value=SimpleNamespace(invoke=lambda messages, *, timeout: response),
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
            "get_structured_model",
            return_value=SimpleNamespace(invoke=lambda messages, *, timeout: response),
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
            "get_structured_model",
            return_value=SimpleNamespace(invoke=lambda messages, *, timeout: response),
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

    def test_uncited_paragraph_among_supported_claims_fails(self):
        sections = [*SECTIONS, {"paragraphs": [{"text": "Uncited."}]}]
        response = FactualValidationReport(
            assessments=[ClaimAssessment(claim_index=0, supported=True)]
        )
        with patch.object(validator, "get_structured_model") as model:
            model.return_value.invoke.return_value = response
            result = validate_factual_support("T", "I", sections, ANALYSIS, REGISTRY)
        self.assertFalse(result["valid"])
        self.assertEqual(result["checked_claims"], 1)
        self.assertEqual(result["unsupported_claims"][0]["claim_index"], 1)

    def test_evidence_from_another_source_is_insufficient(self):
        sections = [{"paragraphs": [{"text": "Claim.", "source_ids": ["S2"]}]}]
        with patch.object(validator, "get_structured_model") as model:
            result = validate_factual_support(
                "T", "I", sections, ANALYSIS, [*REGISTRY, {"id": "S2"}]
            )
        model.assert_not_called()
        self.assertFalse(result["valid"])
        self.assertIn("No evidence", result["unsupported_claims"][0]["reason"])

    def test_global_timeout_is_not_treated_as_a_missing_review(self):
        with patch.object(validator, "get_structured_model") as model:
            model.return_value.invoke.side_effect = DeadlineExceeded()
            with self.assertRaises(DeadlineExceeded):
                validate_factual_support("T", "I", SECTIONS, ANALYSIS, REGISTRY)
            model.return_value.invoke.assert_called_once()

    def test_validator_failure_does_not_crash_pipeline(self) -> None:
        def fail(messages, *, timeout):
            raise RuntimeError("validator unavailable")

        with (
            patch.object(
                validator,
                "get_structured_model",
                return_value=SimpleNamespace(invoke=fail),
            ),
            patch.object(validator.logger, "warning"),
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
