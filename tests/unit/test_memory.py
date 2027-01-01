"""Offline checks for a real temporary ChromaDB and the Memory Manager."""

import io
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from researchpilot import main, run_research_pilot
from researchpilot.agents import graph, memory
from researchpilot.tools import memory as store

OLD = {"title": "Previous source", "url": "https://example.org/old"}
NEW = {"title": "New source", "url": "https://example.org/new"}
QUESTION = "Urban trees"


class MemoryTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.directory = Path(folder) / "db"
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "RESEARCHPILOT_MEMORY_DIR": str(self.directory),
                    "GEMINI_API_KEY": "",
                    "TAVILY_API_KEY": "",
                },
            )
        )
        # Use controlled vectors so CI never downloads a model.
        self.embed = self.enterContext(
            patch.object(
                store,
                "_embedding",
                side_effect=lambda q: {
                    "urban trees": [1.0, 0.0, 0.0],
                    "trees in cities": [0.95, 0.1, 0.0],
                }.get(q, [0.0, 0.0, 1.0]),
            )
        )
        self.enterContext(patch.object(graph, "run_isolated", graph._execute_graph))
        self.enterContext(
            patch.object(
                graph,
                "research_agent",
                return_value={"sources": [NEW], "language": "en"},
            )
        )
        self.analyze = self.enterContext(
            patch.object(
                graph, "analysis_agent", return_value={"grounding": {"kept_facts": 1}}
            )
        )
        self.draft = {
            "report": "# Verified",
            "validation": {"valid": True, "used_source_ids": ["S1"]},
            "registry": [{"id": "S1", **NEW}, {"id": "S2", **OLD}],
        }
        self.enterContext(patch.object(graph, "writer_agent", return_value=self.draft))

    def test_validated_report_is_persisted_and_only_cited_sources_are_saved(self):
        stages = []
        result = run_research_pilot(
            QUESTION, output_format=None, on_stage=stages.append
        )
        self.assertEqual(
            stages, ["memory_recall", "researcher", "analyst", "writer", "memory_save"]
        )
        self.assertEqual(result["memory"]["status"], "saved")
        self.assertTrue((self.directory / "chroma.sqlite3").is_file())
        (hit,) = store.search_reports("trees in cities", "en")
        self.assertEqual(hit["report"], "# Verified")
        self.assertEqual(hit["sources"], [NEW])
        self.assertEqual(store.search_reports("weather"), [])
        self.assertEqual(store.search_reports(QUESTION, "fr"), [])

    def test_upsert_normalizes_question_and_keeps_languages_separate(self):
        store.store_report(QUESTION, "en", "obsolete", [OLD])
        store.store_report("  URBAN   TREES  ", "en", "current", [NEW])
        store.store_report(QUESTION, "fr", "français", [OLD])
        self.assertEqual(
            {r["report"] for r in store.search_reports(QUESTION)},
            {"current", "français"},
        )

    def test_similar_query_reuses_urls_and_never_passes_old_report_to_analyst(self):
        store.store_report(QUESTION, "en", "previous claim", [OLD, NEW])
        result = run_research_pilot("trees in cities", "en", output_format=None)
        self.assertEqual(
            result["memory"],
            {"status": "saved", "matched_reports": 1, "added_sources": 1},
        )
        self.analyze.assert_called_once_with(
            [NEW, OLD],
            user_query="trees in cities",
            language="en",
            plan=[],
            depth="standard",
        )
        self.assertNotIn("previous claim", str(result))

    def test_unvalidated_report_does_not_replace_a_valid_one(self):
        store.store_report(QUESTION, "en", "retained", [OLD])
        self.draft["validation"]["valid"] = False
        result = run_research_pilot(QUESTION, "en", output_format=None)
        self.assertEqual(result["memory"]["status"], "skipped")
        self.assertEqual(store.search_reports(QUESTION)[0]["report"], "retained")

    def test_missing_grounding_prevents_storage(self):
        self.analyze.return_value = {"grounding": {"kept_facts": 0}}
        result = run_research_pilot(QUESTION, output_format=None)
        self.assertEqual(result["memory"]["status"], "skipped")
        self.assertFalse(self.directory.exists())

    def test_invalid_archived_source_does_not_break_fresh_research(self):
        bad = [
            {"url": "https://[bad", "title": "Bad"},
            {"url": "file:///tmp/x", "title": "Local"},
        ]
        merged, added = store.merge_sources([NEW], bad)
        self.assertEqual(merged, [NEW])
        self.assertEqual(added, 0)

    def test_disabled_skips_storage_and_retrieval(self):
        with patch.object(memory, "search_reports") as recall:
            result = run_research_pilot(QUESTION, use_memory=False, output_format=None)
        recall.assert_not_called()
        self.embed.assert_not_called()
        self.assertFalse(self.directory.exists())
        self.assertEqual(result["memory"]["status"], "disabled")

    def test_database_failure_does_not_discard_report(self):
        for method in ("search_reports", "store_report"):
            with (
                self.subTest(method=method),
                patch.object(memory, method, side_effect=OSError("private")),
            ):
                result = run_research_pilot(QUESTION, output_format=None)
                self.assertEqual(result["report"], "# Verified")
                self.assertEqual(result["memory"]["status"], "unavailable")
                self.assertNotIn("private", str(result))

    def test_recall_cli_works_without_keys(self):
        store.store_report(QUESTION, "en", "saved answer", [OLD])
        out = io.StringIO()
        with (
            redirect_stdout(out),
            patch("researchpilot.cli.run_research_pilot") as research,
        ):
            self.assertEqual(main(["--recall", QUESTION]), 0)
        self.assertIn("saved answer", out.getvalue())
        research.assert_not_called()

    def test_prior_sources_are_deduplicated_and_bounded(self):
        fresh = [{"url": f"https://example.org/{i}"} for i in range(20)]
        remembered = [{**OLD, "url": "https://example.org/0#top"}, OLD, OLD]
        remembered.extend(
            {"url": f"https://example.org/old{i}", "title": "Prior"} for i in range(8)
        )
        merged, added = store.merge_sources(fresh, remembered)
        self.assertEqual(added, 3)
        self.assertEqual(len(merged), 20)
        self.assertEqual(merged[:17], fresh[:17])
        self.assertEqual(merged.count(OLD), 1)
