"""Supervise one isolated graph, including blocked synchronous API calls."""

import json
import subprocess
import sys
import time
from collections.abc import Callable
from threading import Timer
from typing import Any

from researchpilot.utils import config
from researchpilot.utils.resilience import DeadlineExceeded

_WORKER_COMMAND = (sys.executable, "-m", "researchpilot.agents.worker")


class ResearchFailure(RuntimeError):
    def __init__(self, stage: str, kind: str):
        self.kind = kind
        message = {
            "grounding": "No evidence excerpts matched the cited pages. Try a more specific question.",
            "network": "Service unreachable or request timed out.",
            "temporary": "Service temporarily unavailable.",
            "auth": "Check provider credentials and permissions.",
            "quota": "Provider quota exhausted.",
            "rate": "Provider rate limit reached.",
        }.get(kind, "Research could not be completed.")
        super().__init__(f"{stage.capitalize()} stage failed. {message}")


def run_isolated(
    state: dict[str, Any], on_stage: Callable[[str], None] | None
) -> dict[str, Any]:
    """Send input over stdin and forward only stage names and the final outcome."""
    deadline = time.monotonic() + config.setting(
        "GLOBAL_TIMEOUT", config.GLOBAL_TIMEOUT
    )
    config.setting("API_TIMEOUT", config.API_TIMEOUT)
    config.setting("MAX_ATTEMPTS", config.MAX_ATTEMPTS, maximum=10)
    stage = "researcher"
    request = json.dumps({"state": state, "deadline": deadline}).encode("ascii")
    try:
        process = subprocess.Popen(
            _WORKER_COMMAND,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise RuntimeError("Could not start the research worker.") from exc
    with process as worker:
        assert worker.stdin is not None and worker.stdout is not None
        expired = False

        def terminate() -> None:
            nonlocal expired
            expired = True
            worker.kill()

        watchdog = Timer(max(0, deadline - time.monotonic()), terminate)
        watchdog.start()
        try:
            try:
                worker.stdin.write(request)
                worker.stdin.close()
            except BrokenPipeError as exc:
                if expired or time.monotonic() >= deadline:
                    raise DeadlineExceeded() from exc
                raise ResearchFailure(stage, "failure") from exc

            for line in worker.stdout:
                if expired or time.monotonic() >= deadline:
                    raise DeadlineExceeded()
                try:
                    event = json.loads(line)
                except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                    raise ResearchFailure(stage, "failure") from exc
                if "stage" in event:
                    stage = event["stage"]
                    if on_stage:
                        on_stage(stage)
                    continue
                # Wait for normal worker cleanup under the same watchdog.
                worker.wait()
                if (
                    expired
                    or time.monotonic() >= deadline
                    or event.get("error") == "deadline"
                ):
                    raise DeadlineExceeded()
                if worker.returncode == 0 and "result" in event:
                    return event["result"]
                raise ResearchFailure(stage, event.get("error", "failure"))
        finally:
            watchdog.cancel()
            watchdog.join()
            if worker.poll() is None:
                worker.kill()
    if expired or time.monotonic() >= deadline:
        raise DeadlineExceeded()
    raise ResearchFailure(stage, "failure")
