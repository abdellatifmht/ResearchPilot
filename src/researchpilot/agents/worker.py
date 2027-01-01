"""Internal entry point for a single research run."""

import json
import sys
from contextlib import redirect_stdout

from researchpilot.agents.graph import _execute_graph
from researchpilot.tools.grounding import NoGroundedEvidence
from researchpilot.utils import resilience


def main() -> None:
    channel = sys.stdout.buffer

    def emit(**event) -> None:
        channel.write(json.dumps(event).encode("ascii") + b"\n")
        channel.flush()

    with redirect_stdout(sys.stderr):
        try:
            request = json.load(sys.stdin.buffer)
            resilience.deadline = request["deadline"]
            resilience.remaining()
            result = _execute_graph(request["state"], lambda stage: emit(stage=stage))
            resilience.remaining()
            emit(result=result)
        except NoGroundedEvidence:
            emit(error="grounding")
        except Exception as exc:  # noqa: BLE001 - never transfer raw errors to the UI
            emit(error=resilience.failure_kind(exc))


if __name__ == "__main__":
    main()
