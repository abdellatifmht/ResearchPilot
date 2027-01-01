"""Verbatim evidence checks use the same documents that the analyst saw."""

import json
import unittest
from unittest.mock import patch

from researchpilot.agents import analyst, graph, writer
from researchpilot.schemas import AnalysisReport, AtomicFact
from researchpilot.tools.grounding import NoGroundedEvidence
from researchpilot.tools.research import tavily_tools

A = "https://example.org/a"
B = "https://example.org/b"
SOURCES = [{"url": A, "title": "Second page title"}, {"url": B}]
FIRST = "The survey included 125 participants."
SECOND = "Le coût était de 3,5 millions d’euros."


def fact(quote, *ids):
    return AtomicFact(
        statement="Proposed interpretation.",
        category="Test",
        evidence=quote,
        source_ids=list(ids),
        confidence="high",
    )


class GroundingTests(unittest.TestCase):
    def setUp(self):
        self.extract = self.enterContext(
            patch.object(tavily_tools, "extract_page_content")
        )
        # Return results out of order. Only the URL identifies a page.
        self.extract.return_value = {
            "results": [
                {
                    "url": B,
                    "raw_content": "Avant.\nLe cou\u0302t était de 3,5\nmillions\u00a0d’euros. Après.",
                },
                {"url": A, "raw_content": "Introduction.\n" + FIRST},
            ]
        }
        self.model = self.enterContext(
            patch.object(analyst, "get_structured_model")
        ).return_value

    def analyze(self, *facts):
        self.model.invoke.return_value = AnalysisReport(
            source_summaries=[], atomic_facts=list(facts), contradictions=[]
        )
        return analyst.analyze_sources(SOURCES, language="fr")

    def test_original_language_and_equivalent_unicode_or_spacing(self):
        result = self.analyze(fact(FIRST, "S1"), fact(SECOND, "S2"))
        self.assertEqual([f.evidence for f in result.atomic_facts], [FIRST, SECOND])
        self.assertEqual(result.grounding.kept_facts, 2)
        self.assertEqual(result.grounding.discarded_facts, 0)
        self.extract.assert_called_once_with([A, B])
        self.model.invoke.assert_called_once()
        self.assertNotIn("raw_content", result.model_dump_json())
        self.assertNotIn("Introduction.", result.model_dump_json())

    def test_only_the_page_named_by_the_id_can_match(self):
        with self.assertRaises(NoGroundedEvidence):
            self.analyze(fact(FIRST, "S2"))

    def test_page_headers_and_titles_are_not_evidence(self):
        for excerpt in (A, "SOURCE ID: S1", "Second page title"):
            with self.subTest(excerpt=excerpt), self.assertRaises(NoGroundedEvidence):
                self.analyze(fact(excerpt, "S1"))

    def test_remove_wrong_attribution_without_renumbering(self):
        result = self.analyze(fact(SECOND, "S1", "S2"), fact("Never stated.", "S1"))
        self.assertEqual(
            result.grounding.model_dump(),
            {
                "kept_facts": 1,
                "discarded_facts": 1,
                "removed_attributions": 1,
            },
        )
        self.assertEqual(result.atomic_facts[0].source_ids, ["S2"])
        self.assertEqual(result.atomic_facts[0].source_urls, [B])
        self.assertNotIn("Never stated.", result.model_dump_json())

    def test_multiple_matches_are_retained(self):
        self.extract.return_value["results"][0]["raw_content"] = FIRST
        result = self.analyze(fact(FIRST, "S1", "S2"))
        self.assertEqual(result.atomic_facts[0].source_ids, ["S1", "S2"])
        self.assertEqual(result.grounding.removed_attributions, 0)

    def test_no_fuzzy_matching_or_truncated_numbers(self):
        for excerpt in (
            "",
            "  ",
            ".",
            "The survey included 126 participants.",
            "The survey ... participants.",
            "The study included 125 participants.",
            "L’enquête comptait 125 participants.",
            "included 12",
            "25 participants.",
            "5 millions d’euros.",
            "Le coût était de 3",
            "participant",
        ):
            with self.subTest(excerpt=excerpt), self.assertRaises(NoGroundedEvidence):
                self.analyze(fact(excerpt, "S1", "S2"))

    def test_empty_or_fabricated_evidence_stops_before_writing(self):
        for facts in ([], [fact("This passage was invented.", "S1")]):
            self.model.invoke.return_value = AnalysisReport(
                source_summaries=[], atomic_facts=facts, contradictions=[]
            )
            with (
                patch.object(graph, "run_isolated", graph._execute_graph),
                patch.object(
                    graph, "research_agent", return_value={"sources": SOURCES}
                ),
                patch.object(graph, "writer_agent") as draft,
                self.assertRaises(NoGroundedEvidence),
            ):
                graph.run_research_pilot(
                    "Question", output_format=None, use_memory=False
                )
            draft.assert_not_called()

    def test_drafting_and_review_receive_only_grounded_material(self):
        analysis = self.analyze(
            fact("Imaginary.", "S1"), fact(SECOND, "S2")
        ).model_dump()
        analysis["source_summaries"] = [{"summary": "Unverified summary."}]
        analysis["contradictions"] = [{"claim": "Unverified contradiction."}]
        draft = {
            "title": "T",
            "introduction": "I",
            "conclusion": "C",
            "sections": [
                {
                    "heading": "H",
                    "paragraphs": [{"text": "Coût.", "source_ids": ["S2"]}],
                }
            ],
        }
        with (
            patch.object(writer, "get_structured_model") as writing,
            patch("researchpilot.agents.validator.get_structured_model") as review,
        ):
            writing.return_value.invoke.return_value = draft
            review.return_value.invoke.return_value = {
                "assessments": [{"claim_index": 0, "supported": True}],
                "scope_alignment": True,
            }
            result = writer.writer_agent(analysis, SOURCES, output_format=None)
        for model in (writing, review):
            request = model.return_value.invoke.call_args.args[0][1].content
            self.assertNotIn("Imaginary.", request)
            self.assertNotIn("Unverified", request)
            self.assertNotIn(A, request)
            self.assertIn(SECOND, request)
        evidence = json.loads(review.return_value.invoke.call_args.args[0][1].content)[
            "evidence"
        ]
        self.assertEqual(evidence, [{"evidence": SECOND, "source_ids": ["S2"]}])
        self.assertEqual(result["validation"]["used_source_ids"], ["S2"])
        self.assertIn("[2]", result["report"])
