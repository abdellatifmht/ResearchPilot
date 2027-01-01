"""Deterministic failures and real local worker supervision, without network calls."""

import os
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

import httpx
import requests
from tavily.errors import InvalidAPIKeyError, UsageLimitExceededError
from tavily.errors import TimeoutError as TavilyTimeout

from researchpilot import run_research_pilot, schemas
from researchpilot.agents import runner
from researchpilot.tools import research
from researchpilot.utils import config, resilience
from researchpilot.utils.resilience import DeadlineExceeded, call_api


def http_error(code, retry_after=None, text=""):
    response = requests.Response()
    response.status_code = code
    response._content = text.encode()
    if retry_after:
        response.headers["Retry-After"] = retry_after
    return requests.HTTPError(response=response)


class RetryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "RESEARCHPILOT_MAX_ATTEMPTS": "3",
                    "RESEARCHPILOT_API_TIMEOUT": "30",
                },
            )
        )
        self.clock = self.enterContext(patch.object(resilience, "time"))
        self.clock.monotonic.return_value = 100
        self.enterContext(patch.object(resilience, "deadline", 280))

    def test_timeouts_recover_on_third_attempt(self):
        for error in [
            TimeoutError(),
            TavilyTimeout(30),
            httpx.ReadTimeout("slow"),
            requests.ConnectionError(),
            ConnectionResetError(),
        ]:
            with self.subTest(error=type(error)):
                self.clock.sleep.reset_mock()
                request = Mock(side_effect=[error, error, "ok"])
                self.assertEqual(call_api(request, "x"), "ok")
                self.assertEqual(request.call_args_list, [call("x", timeout=30)] * 3)
                self.assertEqual(self.clock.sleep.call_args_list, [call(2), call(4)])

    def test_temporary_tavily_rate_limit_without_header(self):
        request = Mock(
            side_effect=[UsageLimitExceededError("Rate limit reached"), "ok"]
        )
        self.assertEqual(call_api(request), "ok")
        self.clock.sleep.assert_called_once_with(2)

    def test_server_errors_stop_after_three_attempts(self):
        for code in (408, 500, 502, 503, 504):
            with self.subTest(code=code):
                self.clock.sleep.reset_mock()
                request = Mock(side_effect=http_error(code))
                with self.assertRaises(requests.HTTPError):
                    call_api(request)
                self.assertEqual(request.call_count, 3)
                self.assertEqual(self.clock.sleep.call_count, 2)

    def test_non_transient_errors_are_never_retried(self):
        for error in [
            InvalidAPIKeyError("x"),
            UsageLimitExceededError("credits"),
            http_error(400),
            http_error(401),
            http_error(403),
            http_error(429, "9", "daily quota exhausted"),
            ValueError("invalid"),
            requests.exceptions.SSLError(),
        ]:
            with self.subTest(error=type(error)):
                request = Mock(side_effect=error)
                with self.assertRaises(type(error)):
                    call_api(request)
                request.assert_called_once()
        self.clock.sleep.assert_not_called()

    def test_provider_delay_and_http_date(self):
        self.clock.time.return_value = 0
        request = Mock(
            side_effect=[
                http_error(429, "7"),
                http_error(503, "Thu, 01 Jan 1970 00:00:12 GMT"),
                "ok",
            ]
        )
        self.assertEqual(call_api(request), "ok")
        self.assertEqual(self.clock.sleep.call_args_list, [call(7), call(12)])

    def test_tavily_header_survives_sdk_and_retries_only_the_failed_call(self):
        with patch.dict(os.environ, {"TAVILY_API_KEY": "dummy"}):
            client = config.get_tavily_client.__wrapped__()
        self.addCleanup(client.close)
        response = http_error(429, "6").response
        assert response is not None
        with patch.object(client.session, "send") as send:

            def limited_then_ok(*args, **kwargs):
                if send.call_count == 1:
                    for hook in client.session.hooks["response"]:
                        hook(response)
                return Mock(status_code=200, json=lambda: {"results": []})

            send.side_effect = limited_then_ok
            with patch.object(research, "get_tavily_client", return_value=client):
                research.tavily_tools.web_search("test")
        self.assertEqual(send.call_count, 2)
        self.clock.sleep.assert_called_once_with(6)

    def test_gemini_sdk_receives_timeout_and_only_one_internal_attempt(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "dummy"}):
            model = config.get_model.__wrapped__()
        assert model.client is not None
        with (
            patch.object(config, "get_model", return_value=model),
            patch.object(
                type(model.client.models),
                "generate_content",
                side_effect=ValueError("intercept"),
            ) as generate,
        ):
            structured = config.get_structured_model(schemas.ReportDraft)
            with self.assertRaisesRegex(ValueError, "intercept"):
                call_api(structured.invoke, "test")
        generate.assert_called_once()
        options = generate.call_args.kwargs["config"].http_options
        self.assertEqual(options.timeout, 30000)
        self.assertEqual(options.retry_options.attempts, 1)

    def test_gemini_wrapped_retry_info(self):
        class ClientError(Exception):
            code = 429

            def __init__(self):
                self.details = {"error": {"details": [{"retryDelay": "8.5s"}]}}

        wrapped = RuntimeError("model error")
        wrapped.__cause__ = ClientError()
        request = Mock(side_effect=[wrapped, "ok"])
        self.assertEqual(call_api(request), "ok")
        self.clock.sleep.assert_called_once_with(8.5)

    def test_remaining_budget_shrinks_timeout(self):
        self.clock.monotonic.return_value = 270
        self.clock.sleep.side_effect = lambda seconds: setattr(
            self.clock.monotonic, "return_value", 270 + seconds
        )
        request = Mock(side_effect=[TimeoutError(), "ok"])
        self.assertEqual(call_api(request), "ok")
        self.assertEqual(request.call_args_list, [call(timeout=10), call(timeout=8)])

    def test_do_not_sleep_past_deadline(self):
        request = Mock(side_effect=http_error(429, "200"))
        with self.assertRaises(DeadlineExceeded):
            call_api(request)
        request.assert_called_once()
        self.clock.sleep.assert_not_called()

    def test_expired_budget_prevents_new_request_and_late_success(self):
        self.clock.monotonic.return_value = 280
        request = Mock()
        with self.assertRaises(DeadlineExceeded):
            call_api(request)
        request.assert_not_called()
        self.clock.monotonic.side_effect = [279, 281]
        with self.assertRaises(DeadlineExceeded):
            call_api(request)
        request.assert_called_once_with(timeout=1)

    def test_limits_configurable_and_validated(self):
        with patch.dict(
            os.environ,
            {"RESEARCHPILOT_MAX_ATTEMPTS": "1", "RESEARCHPILOT_API_TIMEOUT": "7"},
        ):
            request = Mock(side_effect=TimeoutError())
            with self.assertRaises(TimeoutError):
                call_api(request)
            request.assert_called_once_with(timeout=7)
        for value in ("0", "-1", "wrong"):
            with (
                patch.dict(os.environ, {"RESEARCHPILOT_GLOBAL_TIMEOUT": value}),
                self.assertRaises(ValueError),
            ):
                run_research_pilot("x")
        self.clock.sleep.assert_not_called()


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "GEMINI_API_KEY": " ",
                    "TAVILY_API_KEY": " ",
                    "RESEARCHPILOT_GLOBAL_TIMEOUT": "30",
                },
            )
        )

    def test_kill_blocked_worker_and_preserve_previous_report(self):
        command = (
            sys.executable,
            "-c",
            "import sys,time;sys.stdin.read();time.sleep(15)",
        )
        with (
            TemporaryDirectory() as output,
            patch.dict(os.environ, {"RESEARCHPILOT_GLOBAL_TIMEOUT": "1"}),
            patch.object(runner, "_WORKER_COMMAND", command),
        ):
            path = Path(output) / "research_report.md"
            path.write_text("previous", encoding="utf8")
            start = time.monotonic()
            with self.assertRaises(DeadlineExceeded):
                run_research_pilot("x", output_dir=output)
            elapsed = time.monotonic() - start
            self.assertLess(elapsed, 5)
            self.assertGreaterEqual(elapsed, 0.9)
            self.assertEqual(path.read_text(encoding="utf8"), "previous")

    def test_worker_transmits_progress_and_result(self):
        program = """
from researchpilot.agents import graph, worker
graph.research_agent=lambda question,**kwargs: {"sources":[{"url":"https://example.org"}],"language":"fr"}
graph.analysis_agent=lambda *args,**kwargs: {"facts":["test"]}
graph.writer_agent=lambda **kwargs: {"report":"# Résumé", "validation":{"valid":True}}
worker.main()
"""
        stages = []
        with (
            patch.object(runner, "_WORKER_COMMAND", (sys.executable, "-c", program)),
            TemporaryDirectory() as output,
        ):
            result = run_research_pilot(
                "Énergie", output_dir=output, on_stage=stages.append, use_memory=False
            )
            self.assertEqual(stages, ["researcher", "analyst", "writer"])
            self.assertTrue(result["report_validated"])
            self.assertEqual(
                Path(result["export_path"]).read_text(encoding="utf8"), "# Résumé"
            )
            self.assertEqual(result["query"], "Énergie")

    def test_worker_sanitizes_errors_without_credentials(self):
        stages = []
        with self.assertRaises(runner.ResearchFailure) as error:
            run_research_pilot(
                "private input",
                output_format=None,
                on_stage=stages.append,
                use_memory=False,
            )
        self.assertEqual(stages, ["researcher"])
        self.assertNotIn("private input", str(error.exception))
        self.assertNotIn("API_KEY", str(error.exception))
