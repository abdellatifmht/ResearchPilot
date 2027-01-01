import io
import os
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import ANY, Mock, patch

from langchain_core.messages import AIMessage

from researchpilot import main, run_research_pilot, schemas
from researchpilot.agents import graph, researcher
from researchpilot.tools import research
from researchpilot.utils import config
from researchpilot.utils.resilience import DeadlineExceeded

URL = "https://example.org/series"
CLAIM = "La série compte cinq épisodes."


class WorkflowTests(unittest.TestCase):
    def test_cli_missing_keys(self):
        error = io.StringIO()
        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "", "TAVILY_API_KEY": ""}),
            redirect_stderr(error),
        ):
            self.assertEqual(main(["Test"]), 2)
        self.assertIn("GEMINI_API_KEY", error.getvalue())
        self.assertIn("TAVILY_API_KEY", error.getvalue())

    def test_cli_global_timeout(self):
        error = io.StringIO()
        with (
            patch.dict(
                os.environ, {"GEMINI_API_KEY": "dummy", "TAVILY_API_KEY": "dummy"}
            ),
            patch(
                "researchpilot.cli.run_research_pilot", side_effect=DeadlineExceeded()
            ),
            redirect_stderr(error),
        ):
            self.assertEqual(main(["test"]), 1)
        self.assertIn("global time limit", error.getvalue())

    def test_empty_query_is_rejected_before_research(self):
        with self.assertRaisesRegex(ValueError, "empty"):
            run_research_pilot("   ")

    def test_research_through_export(self):
        # Exercise both LangGraph workflows, mocking only the two providers.
        tavily = Mock()
        tavily.search.return_value = {
            "results": [
                {"url": URL, "score": 0.91, "title": "Series", "content": CLAIM}
            ]
        }
        tavily.extract.return_value = {"results": [{"url": URL, "raw_content": CLAIM}]}
        model = Mock()
        model.bind_tools.return_value.invoke.side_effect = [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "search",
                        "name": "web_search",
                        "args": {"query": "Episode count"},
                    }
                ],
            ),
            AIMessage(content='{"language":"en","summary":"Five episodes."}'),
        ]
        analysis_model = Mock()
        analysis_model.invoke.return_value = schemas.AnalysisReport(
            source_summaries=[schemas.SourceSummary(source_url=URL, summary=CLAIM)],
            atomic_facts=[
                schemas.AtomicFact(
                    statement=CLAIM, category="Série", source_urls=[URL], evidence=CLAIM
                )
            ],
            contradictions=[],
        )

        analysis_model.invoke.side_effect = [
            TimeoutError(),
            analysis_model.invoke.return_value,
        ]

        def draft(text: str):
            return schemas.ReportDraft(
                title="Série",
                introduction="Présentation",
                sections=[
                    schemas.ReportSection(
                        heading="Durée",
                        paragraphs=[
                            schemas.ReportParagraph(text=text, source_ids=["S1"])
                        ],
                    )
                ],
                conclusion="Fin",
            )

        writing_model = Mock()
        writing_model.invoke.side_effect = [draft("Six épisodes."), draft(CLAIM)]
        validation_model = Mock()
        validation_model.invoke.side_effect = [
            schemas.FactualValidationReport(
                scope_alignment=True,
                assessments=[
                    schemas.ClaimAssessment(claim_index=0, supported=ok, reason=reason)
                ],
            )
            for ok, reason in [(False, "Wrong count"), (True, "Supported")]
        ]
        planning_model = Mock()
        planning_model.invoke.return_value = {
            "topics": [
                {"heading": "Série", "question": "Nombre d’épisodes de la série ?"}
            ]
        }
        model.with_structured_output.side_effect = {
            schemas.ResearchPlan: planning_model,
            schemas.AnalysisReport: analysis_model,
            schemas.ReportDraft: writing_model,
            schemas.FactualValidationReport: validation_model,
        }.__getitem__
        with (
            patch.object(graph, "run_isolated", graph._execute_graph),
            patch("researchpilot.utils.resilience.time.sleep") as pause,
            patch.dict(os.environ, {"RESEARCHPILOT_MAX_ATTEMPTS": "3"}),
            TemporaryDirectory() as output,
            patch.object(researcher, "get_model", return_value=model),
            patch.object(config, "get_model", return_value=model),
            patch.object(research, "get_tavily_client", return_value=tavily),
        ):
            result = run_research_pilot(
                "Episode count?", language="fr-FR", output_dir=output, use_memory=False
            )
            self.assertEqual(result["language"], "fr")
            self.assertTrue(result["report_validated"])
            self.assertEqual(
                result["validation"]["grounding"],
                {"kept_facts": 1, "discarded_facts": 0, "removed_attributions": 0},
            )
            self.assertEqual(len(result["sources"]), 1)
            pause.assert_called_once_with(2)
            self.assertEqual(analysis_model.invoke.call_count, 2)
            self.assertEqual(tavily.search.call_count, 4)
            self.assertEqual(
                result["validation"]["coverage"]["followup"], "no_new_sources"
            )
            tavily.extract.assert_called_once_with([URL], timeout=ANY)
            self.assertIn(
                "Episode count?", analysis_model.invoke.call_args.args[0][-1].content
            )
            self.assertEqual(writing_model.invoke.call_count, 2)
            self.assertIn(
                "Wrong count", writing_model.invoke.call_args.args[0][-1].content
            )
            self.assertEqual(validation_model.invoke.call_count, 2)
            path = Path(output) / "research_report.md"
            self.assertEqual(Path(result["export_path"]), path)
            report = path.read_text(encoding="utf-8")
            self.assertEqual(result["report"], report)
            self.assertIn("cinq épisodes", report)
            self.assertNotIn("Six épisodes", report)
            self.assertIn("## Références", report)
            self.assertIn("[1]", report)
            self.assertIn(URL, report)


class SearchTests(unittest.TestCase):
    def test_keeps_strongest_url_and_limits_results(self):
        hits = [
            {"url": URL + "/#top", "title": "A", "score": 0.45},
            {"url": URL, "title": "B", "score": 0.85},
            {"url": "https://example.net", "title": "C", "score": 0.55},
            {"url": "file:///local", "title": "D", "score": 0.99},
        ]
        self.assertEqual(
            [s["title"] for s in research.filter_sources(hits)], ["B", "C"]
        )
        tools = research.TavilySearchTools()
        with patch.object(
            tools,
            "web_search",
            side_effect=[hits, research.ResearchError("timeout"), []],
        ):
            self.assertEqual([s["title"] for s in tools.search("query", 1)], ["B"])

    def test_partial_results_survive_dns_failure_and_malformed_hits(self):
        with patch.object(research, "get_tavily_client") as client:
            client.return_value.search.side_effect = [
                OSError("DNS failure"),
                {
                    "results": [
                        None,
                        {"url": "https://example.org:bad/", "title": "X", "score": 1.0},
                    ]
                },
                {"results": [{"url": URL, "title": "B", "score": 0.7}]},
            ]
            results = research.TavilySearchTools().search("question")
        self.assertEqual([item["url"] for item in results], [URL])

    def test_failed_search_does_not_look_like_empty_results(self):
        tools = research.TavilySearchTools()
        with (
            patch.object(
                tools, "web_search", side_effect=research.ResearchError("timeout")
            ),
            self.assertRaises(research.ResearchError),
        ):
            tools.search("query")
