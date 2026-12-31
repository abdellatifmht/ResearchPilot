"""Contracts between the agent graphs and the reusable tools."""

import unittest
from unittest.mock import ANY, patch

from researchpilot.schemas import ClaimAssessment, FactualValidationReport
from researchpilot.tools import research
from researchpilot.tools.analysis import prepare_sources
from researchpilot.tools.citations import build_source_registry, reference_numbers
from researchpilot.tools.validation import merge_assessments, prepare_claims


class ResearchToolTests(unittest.TestCase):
    def setUp(self):
        self.tools = {entry.name: entry for entry in research.research_tools}
        self.client = self.enterContext(
            patch.object(research, "get_tavily_client")
        ).return_value

    def test_registered_tools_call_the_expected_provider_methods(self):
        self.assertEqual(
            set(self.tools),
            {"web_search", "extract_page_content", "map_website", "crawl_website"},
        )
        url = "https://example.org"
        page = {"url": url, "raw_content": "Text"}
        self.client.search.return_value = {
            "results": [{"url": url, "title": "Example", "score": 0.8}]
        }
        hits = self.tools["web_search"].invoke({"query": "topic", "max_results": 1})
        self.assertEqual([hit["url"] for hit in hits], [url])
        self.client.extract.return_value = {"results": [None, {}, page]}
        pages = self.tools["extract_page_content"].invoke({"urls": [" ", url, url]})
        self.assertEqual(pages["results"], [page])
        self.client.extract.assert_called_once_with([url], timeout=ANY)
        self.client.map.return_value = {"results": [url]}
        self.assertEqual(self.tools["map_website"].invoke({"url": url}), [url])
        self.client.map.assert_called_once_with(url, timeout=ANY)
        self.client.crawl.return_value = {"results": [page, None]}
        self.assertEqual(self.tools["crawl_website"].invoke({"url": url}), [page])
        self.client.crawl.assert_called_once_with(url, 2, timeout=ANY)

    def test_reject_invalid_tool_inputs_before_provider_calls(self):
        for name, args in [
            ("web_search", {"query": "  "}),
            ("web_search", {"query": "topic", "max_results": 21}),
            ("extract_page_content", {"urls": ["  "]}),
            ("map_website", {"url": " "}),
            ("crawl_website", {"url": "https://example.org", "max_depth": 6}),
        ]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.tools[name].invoke(args)
        self.assertEqual(self.client.mock_calls, [])

    def test_partial_extraction_keeps_the_original_source_number(self):
        self.client.extract.return_value = {
            "results": [
                {"url": "https://example.org/b", "raw_content": "Page B"},
                {"url": "https://other.example", "raw_content": "Unexpected"},
            ]
        }
        text, readable = prepare_sources(
            [{"url": "https://example.org/a"}, {"url": "https://example.org/b"}]
        )
        self.assertEqual([entry["id"] for entry in readable], ["S2"])
        self.assertIn("SOURCE ID: S2", text)
        self.assertNotIn("Unexpected", text)

    def test_parse_fenced_block_and_plain_response(self):
        block = {
            "type": "text",
            "text": '```json\n{"summary":"Résumé","language":"FR"}\n```',
        }
        self.assertEqual(research.parse_summary([block]), ("fr", "Résumé"))
        self.assertEqual(research.parse_summary("Free text"), ("", "Free text"))


class ReportToolTests(unittest.TestCase):
    def test_reference_forms_resolve_once(self):
        url = "https://example.org/page"
        registry = build_source_registry([{"url": url}])
        self.assertEqual(reference_numbers(["S1", url, 1, "[1]"], registry), [1])
        with self.assertRaises(ValueError):
            reference_numbers(["S2"], registry)

    def test_rejected_claim_does_not_shift_remaining_indices(self):
        claims, _, rejected = prepare_claims(
            [
                {
                    "paragraphs": [
                        {"text": "Uncited"},
                        {"text": "Cited", "source_ids": ["S1"]},
                    ]
                }
            ],
            {"atomic_facts": [{"evidence": "Text", "source_ids": ["S1"]}]},
            [{"id": "S1"}],
            "en",
        )
        self.assertEqual([claim["claim_index"] for claim in claims], [1])
        report = FactualValidationReport(
            assessments=[
                ClaimAssessment(claim_index=1, supported=False, reason="Unsupported"),
                ClaimAssessment(claim_index=1, supported=True),
            ]
        )
        result = merge_assessments(report, claims, rejected, "en")
        self.assertFalse(result["valid"])
        self.assertEqual(result["checked_claims"], 1)
        self.assertEqual(
            [c["claim_index"] for c in result["unsupported_claims"]], [0, 1]
        )
