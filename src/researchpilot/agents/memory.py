"""Memory Manager nodes for retrieval before research and storage after review."""

from typing import Any

from researchpilot.agents.state import ResearchPilotState
from researchpilot.tools.memory import search_reports, store_report
from researchpilot.utils.resilience import DeadlineExceeded


def recall_memory(state: ResearchPilotState) -> dict[str, Any]:
    """Only prior source locations may re-enter the analysis workflow."""
    try:
        matches = search_reports(state["query"], state["language"])
        sources = [source for match in matches for source in match["sources"]]
    except DeadlineExceeded:
        raise
    except Exception:  # noqa: BLE001 - local memory is optional
        return {
            "memory": {**state["memory"], "status": "unavailable"},
            "remembered_sources": [],
        }
    return {
        "remembered_sources": sources,
        "memory": {"status": "ready", "matched_reports": len(matches)},
    }


def save_memory(state: ResearchPilotState) -> dict[str, Any]:
    """Store only a validated report and the sources it actually cites."""
    memory = state["memory"]
    if memory["status"] == "unavailable":
        return {"memory": memory}
    result = state["writer_result"]
    validation = result.get("validation", {})
    used = set(validation.get("used_source_ids", []))
    sources = [
        {"url": entry["url"], "title": entry["title"]}
        for entry in result.get("registry", [])
        if entry["id"] in used
    ]
    if (
        validation.get("valid") is not True
        or not state["analysis_report"].get("grounding", {}).get("kept_facts")
        or not sources
        or not result.get("report")
    ):
        return {"memory": {**memory, "status": "skipped"}}
    try:
        store_report(state["query"], state["language"], result["report"], sources)
    except DeadlineExceeded:
        raise
    except Exception:  # noqa: BLE001 - return the completed report even if storage fails
        return {"memory": {**memory, "status": "unavailable"}}
    return {"memory": {**memory, "status": "saved"}}
