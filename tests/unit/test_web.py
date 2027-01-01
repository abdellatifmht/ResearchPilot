import json
import os
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch

from researchpilot import web
from researchpilot.agents import graph
from researchpilot.utils.resilience import DeadlineExceeded


class InterfaceTests(unittest.TestCase):
    server: ThreadingHTTPServer

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
        cls.addClassCleanup(cls.server.server_close)
        Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        self.enterContext(patch.object(web.Handler, "log_message"))
        self.enterContext(patch.dict(os.environ, {key: "dummy" for key in web.KEYS}))

    def request(self, path="/api/research", data=None, **headers):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(conn.close)
        if data is None:
            conn.request("GET", path, headers=headers)
        else:
            headers.setdefault("Content-Type", "application/json")
            conn.request("POST", path, body=json.dumps(data), headers=headers)
        response = conn.getresponse()
        return response.status, response.read().decode()

    def test_only_public_files_are_served(self):
        for path in web.ASSETS:
            with self.subTest(path=path):
                status, body = self.request(path)
                self.assertEqual(status, 200)
                self.assertTrue(body)
        for path in ("/.env", "/../graph.py", "/__init__.py"):
            self.assertEqual(self.request(path)[0], 404)

    def test_status_only_exposes_missing_key_names(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            status, body = self.request("/api/status")
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"missing": ["GEMINI_API_KEY"]})
            with patch.object(web, "run_research_pilot") as run:
                self.assertEqual(self.request(data={"query": "hello"})[0], 503)
                run.assert_not_called()

    def test_rejects_other_origins_and_invalid_requests(self):
        with patch.object(web, "run_research_pilot") as run:
            query = {"query": "hello"}
            self.assertEqual(
                self.request(data=query, Origin="https://example.org")[0], 403
            )
            self.assertEqual(self.request(data=query, Host="example.org")[0], 403)
            self.assertEqual(
                self.request(data=query, **{"Content-Type": "text/plain"})[0], 415
            )
            for data in (
                [],
                {},
                {"query": " "},
                {"query": "x" * 2001},
                {"query": "x", "use_memory": "false"},
                {**query, "language": "xx"},
                {**query, "depth": "unbounded"},
                {**query, "depth": []},
            ):
                self.assertEqual(self.request(data=data)[0], 400)
            run.assert_not_called()

    def test_network_error_preserves_stage_context_without_exposing_secrets(self):
        def fail(*args, **kwargs):
            kwargs["on_stage"]("analyst")
            raise RuntimeError("private") from TimeoutError("credentials")

        with patch.object(web, "run_research_pilot", side_effect=fail):
            _, body = self.request(data={"query": "test"})
        stage, failure = [json.loads(line) for line in body.splitlines()]
        self.assertEqual(stage["stage"], "analyst")
        self.assertIn("délai", failure["error"])
        self.assertNotIn("private", body)
        self.assertNotIn("credentials", body)

    def test_missing_excerpts_explains_why_there_is_no_report(self):
        with patch.object(
            web,
            "run_research_pilot",
            side_effect=web.ResearchFailure("analyst", "grounding"),
        ):
            _, body = self.request(data={"query": "test"})
        self.assertIn("Aucun extrait", json.loads(body)["error"])
        self.assertFalse(web.busy.locked())

    def test_deadline_releases_web_lock(self):
        with patch.object(web, "run_research_pilot", side_effect=DeadlineExceeded()):
            _, body = self.request(data={"query": "test"})
        self.assertIn("Délai global", json.loads(body)["error"])
        self.assertFalse(web.busy.locked())

    def test_busy_server_and_provider_error(self):
        with web.busy:
            self.assertEqual(self.request(data={"query": "test"})[0], 409)
        with patch.object(
            web, "run_research_pilot", side_effect=RuntimeError("private")
        ):
            _, body = self.request(data={"query": "test"})
        self.assertIn("error", json.loads(body))
        self.assertNotIn("private", body)
        self.assertFalse(web.busy.locked())

    def test_graph_streams_stages_and_only_cited_sources_without_exporting(self):
        source = {
            "id": "S1",
            "reference": 1,
            "url": "https://example.org",
            "title": "Test",
        }
        draft = {
            "report": "# Rapport",
            "registry": [source, {**source, "id": "S2"}],
            "validation": {
                "valid": False,
                "used_source_ids": ["S1"],
                "factual": {
                    "checked_claims": 1,
                    "unsupported_claims": [
                        {"text": "À revoir", "reason": "Preuve insuffisante."}
                    ],
                    "scope_alignment": False,
                    "scope_comment": "Le titre est trop large.",
                },
            },
        }
        with (
            patch.object(graph, "run_isolated", graph._execute_graph),
            patch.object(
                graph,
                "research_agent",
                return_value={"sources": [source], "language": "en"},
            ),
            patch.object(
                graph,
                "analysis_agent",
                return_value={
                    "atomic_facts": [{"evidence": "private evidence"}],
                    "grounding": {
                        "kept_facts": 1,
                        "discarded_facts": 2,
                        "removed_attributions": 0,
                    },
                },
            ),
            patch.object(graph, "writer_agent", return_value=draft) as writer,
        ):
            status, body = self.request(
                data={
                    "query": "  test  ",
                    "language": "fr",
                    "use_memory": False,
                    "depth": "deep",
                }
            )
        self.assertEqual(status, 200)
        self.assertIsNone(writer.call_args.kwargs["output_format"])
        self.assertEqual(writer.call_args.kwargs["language"], "fr")
        self.assertEqual(writer.call_args.kwargs["depth"], "deep")
        *steps, last = [json.loads(line) for line in body.splitlines()]
        self.assertEqual(
            [step["stage"] for step in steps], ["researcher", "analyst", "writer"]
        )
        result = last["result"]
        self.assertEqual(result["query"], "test")
        self.assertEqual(result["depth"], "deep")
        self.assertEqual(result["memory"]["status"], "disabled")
        self.assertEqual(result["grounding"]["discarded_facts"], 2)
        self.assertNotIn("private evidence", body)
        self.assertEqual(result["report"], "# Rapport")
        self.assertFalse(result["validated"])
        self.assertEqual(result["unsupported"], ["À revoir"])
        self.assertEqual(result["language"], "fr")
        self.assertFalse(result["aligned"])
        self.assertEqual(result["scope"], "Le titre est trop large.")
        self.assertEqual(result["reasons"], ["Preuve insuffisante."])
        self.assertEqual(len(result["sources"]), 1)
        self.assertEqual(result["sources"][0]["url"], source["url"])
