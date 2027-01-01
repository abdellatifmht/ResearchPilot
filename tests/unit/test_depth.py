"""Offline checks of planned, bounded research with simulated providers."""

import io
import json
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from researchpilot import main, run_research_pilot, schemas, web
from researchpilot.agents import graph, researcher
from researchpilot.depth import PROFILES
from researchpilot.tools import research
from researchpilot.tools.coverage import assess_coverage, evidence_gaps
from researchpilot.tools.grounding import NoGroundedEvidence
from researchpilot.utils import config
from researchpilot.utils.resilience import DeadlineExceeded

PLAN = [
    {"heading": "Ombre", "question": "Quel effet a l’ombre des arbres ?"},
    {"heading": "Eau", "question": "Quels sont les besoins en eau des arbres ?"},
]
A = {"url": "https://example.org/a", "title": "Arbres", "score": 0.8}
B = {"url": "https://example.org/b", "title": "Eau", "score": 0.9}


def fact(i, text):
    return {
        "category": PLAN[i]["heading"],
        "statement": text,
        "source_ids": [f"S{i + 1}"],
        "evidence": text,
    }


def analysis(*facts):
    return {"source_summaries": [], "atomic_facts": list(facts), "contradictions": []}


def section(i, text):
    return {
        "heading": PLAN[i]["heading"],
        "paragraphs": [{"text": text, "source_ids": [f"S{i + 1}"]}],
    }


def review(*indices):
    return {
        "scope_alignment": True,
        "assessments": [
            {"claim_index": i, "supported": True, "topic_indices": topics}
            for i, topics in enumerate(indices)
        ],
    }


class DepthTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(graph, "run_isolated", graph._execute_graph))
        self.collect = self.enterContext(
            patch.object(
                graph, "research_agent", return_value={"plan": PLAN, "sources": [A]}
            )
        )
        self.tavily = self.enterContext(
            patch.object(research, "get_tavily_client")
        ).return_value
        self.tavily.search.return_value = {"results": [A, B]}
        self.tavily.extract.side_effect = [
            {
                "results": [
                    {"url": A["url"], "raw_content": "x" * 7000 + " Ombre fraîche."}
                ]
            },
            {"results": [{"url": B["url"], "raw_content": "Arrosage utile."}]},
        ]
        self.models = {
            schema: Mock()
            for schema in (
                schemas.ResearchPlan,
                schemas.AnalysisReport,
                schemas.ReportSection,
                schemas.ReportOverview,
                schemas.ReportDraft,
                schemas.FactualValidationReport,
            )
        }
        model = self.enterContext(patch.object(config, "get_model")).return_value
        model.with_structured_output.side_effect = self.models.__getitem__
        self.models[schemas.AnalysisReport].invoke.side_effect = [
            analysis(fact(0, "Ombre fraîche."), fact(0, "Inventé.")),
            analysis(fact(1, "Arrosage utile.")),
        ]
        self.models[schemas.ReportSection].invoke.side_effect = [
            section(0, "Ombre fraîche."),
            section(1, "Arrosage utile."),
        ]
        self.overview = {
            "title": "Arbres",
            "introduction": "Deux thèmes.",
            "conclusion": "Bilan.",
        }
        self.models[schemas.ReportOverview].invoke.return_value = self.overview
        self.models[schemas.ReportDraft].invoke.return_value = {
            **self.overview,
            "sections": [section(0, "Ombre fraîche.")],
        }
        self.models[schemas.FactualValidationReport].invoke.return_value = review(
            [0], [1]
        )
        self.stages = []

    def research(self, depth="standard"):
        return run_research_pilot(
            "Les arbres",
            "fr",
            depth=depth,
            output_format=None,
            use_memory=False,
            on_stage=self.stages.append,
        )

    def test_section_writing_uses_new_stable_ids_and_only_grounded_facts(self):
        result = self.research("deep")
        self.assertEqual(self.stages, ["researcher", "analyst", "supplement", "writer"])
        self.assertEqual(
            [c.args[0] for c in self.tavily.extract.call_args_list],
            [[A["url"]], [B["url"]]],
        )
        self.assertEqual(self.tavily.search.call_count, 2)
        self.assertEqual(
            self.tavily.search.call_args_list[0].args[0], PLAN[1]["question"]
        )
        self.assertEqual(result["validation"]["grounding"]["discarded_facts"], 1)
        calls = self.models[schemas.ReportSection].invoke.call_args_list
        self.assertEqual(len(calls), 2)
        for i, call in enumerate(calls):
            data = json.loads(call.args[0][1].content)
            self.assertEqual(data["plan"], [PLAN[i]])
            self.assertEqual(data["target_words"], [1275, 2125])
            self.assertEqual(
                [s["id"] for s in data["available_sources"]], [f"S{i + 1}"]
            )
            self.assertNotIn("Inventé", str(data))
        self.assertTrue(result["report_validated"])
        self.assertIn("Arrosage utile [2].", result["report"])
        payload = web.report_payload(result)
        self.assertEqual(payload["depth"], "deep")
        self.assertEqual(payload["coverage"]["followup"], "completed")
        self.assertEqual(
            [t["covered"] for t in payload["coverage"]["topics"]], [True, True]
        )
        self.assertNotIn("raw_content", str(payload))

    def test_missing_supported_topic_gets_one_revision_then_is_reported(self):
        self.models[schemas.FactualValidationReport].invoke.side_effect = [
            review([0], []),
            review([0]),
        ]
        result = self.research()
        correction = self.models[schemas.ReportDraft].invoke
        correction.assert_called_once()
        data = json.loads(correction.call_args.args[0][1].content)
        self.assertEqual(
            data["validation_feedback"]["unanswered_questions"], [PLAN[1]["question"]]
        )
        self.assertEqual(data["target_words"], [1500, 2500])
        self.assertFalse(result["validation"]["coverage"]["topics"][1]["covered"])

    def test_no_evidence_in_either_batch_stops_before_writing(self):
        self.models[schemas.AnalysisReport].invoke.side_effect = [
            analysis(fact(0, "Inventé.")),
            analysis(fact(1, "Absent.")),
        ]
        with self.assertRaises(NoGroundedEvidence):
            self.research("brief")
        self.tavily.search.assert_called_once()
        self.models[schemas.ReportDraft].invoke.assert_not_called()
        self.models[schemas.ReportSection].invoke.assert_not_called()

    def test_transient_supplement_failure_preserves_first_batch(self):
        self.tavily.search.side_effect = research.ResearchError()
        result = self.research()
        coverage = result["validation"]["coverage"]
        self.assertEqual(coverage["followup"], "unavailable")
        self.assertEqual([row["facts"] for row in coverage["topics"]], [1, 0])
        self.assertIn("Ombre fraîche [1].", result["report"])

    def test_empty_initial_search_can_recover(self):
        self.collect.return_value = {"plan": PLAN[:1], "sources": []}
        self.tavily.search.return_value = {"results": [A]}
        result = self.research()
        self.assertEqual(result["validation"]["coverage"]["followup"], "completed")
        self.assertEqual(result["validation"]["grounding"]["kept_facts"], 1)
        self.assertIn("Ombre fraîche [1].", result["report"])

    def test_supplement_cannot_bypass_global_deadline(self):
        self.tavily.search.side_effect = DeadlineExceeded()
        with self.assertRaises(DeadlineExceeded):
            self.research()

    def test_sufficient_evidence_skips_supplement(self):
        self.collect.return_value = {"plan": PLAN[:1], "sources": [A]}
        self.tavily.extract.side_effect = [
            {"results": [{"url": A["url"], "raw_content": "Ombre fraîche. Air frais."}]}
        ]
        self.models[schemas.AnalysisReport].invoke.side_effect = [
            analysis(fact(0, "Ombre fraîche."), fact(0, "Air frais."))
        ]
        result = self.research("brief")
        self.tavily.search.assert_not_called()
        self.assertNotIn("supplement", self.stages)
        self.assertEqual(result["validation"]["coverage"]["followup"], "not_needed")

    def test_profiles_limit_extraction_and_plan(self):
        self.tavily.extract.side_effect = None
        self.tavily.extract.return_value = {
            "results": [{"url": A["url"], "raw_content": "x" * 30000}]
        }
        self.models[schemas.ResearchPlan].invoke.return_value = {
            "topics": [
                *PLAN,
                *PLAN,
                *[{"heading": str(n), "question": "Which trees?"} for n in range(8)],
            ]
        }
        for depth, profile in PROFILES.items():
            with self.subTest(depth=depth):
                topics = researcher.plan_research("Trees", "en", depth)
                self.assertEqual(len(topics), profile.max_topics)
                self.assertEqual(
                    len({t["heading"] for t in topics}), profile.max_topics
                )
                page = research.tavily_tools.read_pages([A["url"]], profile.page_chars)[
                    "results"
                ][0]
                self.assertEqual(len(page["raw_content"]), profile.page_chars)

    def test_duplicates_do_not_hide_gaps(self):
        facts = [fact(0, "Ombre fraîche."), fact(0, "Ombre  fraîche.")]
        self.assertEqual(evidence_gaps(PLAN, facts, 2), PLAN[::-1])

    def test_only_supported_known_paragraphs_count(self):
        report = schemas.FactualValidationReport.model_validate(
            review([0], [1], [0, 1])
        )
        claims = [{"claim_index": 0}, {"claim_index": 1}]
        self.assertEqual(
            assess_coverage(PLAN, report, claims, [claims[1]]), [True, False]
        )
        report.assessments[0].topic_indices = None
        self.assertEqual(
            assess_coverage(PLAN, report, claims, [claims[1]]), [None, None]
        )

    def test_invalid_depth_rejected_before_search(self):
        with self.assertRaises(ValueError):
            self.research("invalid")
        self.collect.assert_not_called()

    def test_cli_forwards_depth(self):
        with (
            patch.dict(os.environ, {key: "dummy" for key in web.KEYS}),
            redirect_stdout(io.StringIO()),
            patch(
                "researchpilot.cli.run_research_pilot",
                return_value={"report_validated": True},
            ) as run,
        ):
            self.assertEqual(main(["--depth", "deep", "Trees"]), 0)
        self.assertEqual(run.call_args.kwargs["depth"], "deep")
