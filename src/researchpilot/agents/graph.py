from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from langgraph.graph import END, START, StateGraph

from researchpilot.agents.analyst import analysis_agent
from researchpilot.agents.memory import recall_memory, save_memory
from researchpilot.agents.researcher import research_agent
from researchpilot.agents.runner import run_isolated
from researchpilot.agents.state import ResearchPilotState
from researchpilot.agents.writer import writer_agent
from researchpilot.depth import PROFILES
from researchpilot.languages import SUPPORTED_LANGUAGES
from researchpilot.tools.analysis import UnreadableSources
from researchpilot.tools.citations import build_source_registry
from researchpilot.tools.coverage import evidence_gaps, fact_counts
from researchpilot.tools.grounding import NoGroundedEvidence
from researchpilot.tools.memory import merge_sources
from researchpilot.tools.research import ResearchError, additional_sources
from researchpilot.tools.write import ReportWritingTools
from researchpilot.utils.resilience import failure_kind


def run_researcher(state: ResearchPilotState) -> dict[str, Any]:
    """Run research and preserve its summary and source records."""
    try:
        result = research_agent(
            state["query"], depth=state["depth"], language=state["language"]
        )
        profile = PROFILES[state["depth"]]
        sources, added = merge_sources(
            result.get("sources") or [],
            state["remembered_sources"],
            limit=20 - 2 * profile.followup_queries,
        )
        return {
            "memory": {**state["memory"], "added_sources": added},
            "research_output": result.get("summary", ""),
            "plan": result.get("plan", []),
            "sources": sources,
            "language": state.get("language") or result.get("language") or "en",
        }
    except Exception as exc:
        raise RuntimeError("Research stage failed.") from exc


def run_analysis(state: ResearchPilotState) -> dict[str, Any]:
    """Analyze the collected sources in the requested language."""
    sources = state.get("sources") or []

    profile = PROFILES[state["depth"]]
    try:
        if not sources:
            raise UnreadableSources("The researcher returned no sources.")
        result = analysis_agent(
            sources,
            user_query=state["query"],
            language=state.get("language", "en"),
            depth=state["depth"],
            plan=state["plan"],
        )
        gaps = (
            evidence_gaps(
                state["plan"], result.get("atomic_facts", []), profile.facts_per_topic
            )
            if state["plan"]
            else []
        )
        return {"analysis_report": result, "gaps": gaps[: profile.followup_queries]}

    except UnreadableSources:
        if not state["plan"]:
            raise
        return {
            "analysis_report": {},
            "gaps": state["plan"][: profile.followup_queries],
        }

    except NoGroundedEvidence:
        raise
    except Exception as exc:
        raise RuntimeError("Analysis stage failed.") from exc


def run_supplement(state: ResearchPilotState) -> dict[str, Any]:
    """One pass over new pages only. Preserve the first batch and its ids."""
    sources = state["sources"]
    previous = state["analysis_report"]
    try:
        extra = additional_sources(
            [item["question"] for item in state["gaps"]], sources
        )
        if not extra:
            return {"followup": "no_new_sources"}
        combined = sources + extra
        batch = build_source_registry(combined)[len(sources) :]
        result = analysis_agent(
            batch,
            user_query=state["query"],
            language=state["language"],
            plan=state["plan"],
            depth=state["depth"],
        )
    except Exception as exc:
        kind = failure_kind(exc)
        if kind in {"deadline", "quota", "auth"}:
            raise
        if previous.get("atomic_facts") and (
            isinstance(exc, (UnreadableSources, ResearchError))
            or kind in {"temporary", "network", "rate"}
        ):
            return {"followup": "unavailable"}
        raise
    if previous:
        for key in ("atomic_facts", "source_summaries", "contradictions"):
            result[key] = previous[key] + result[key]
        for key, count in previous["grounding"].items():
            result["grounding"][key] += count
    return {"sources": combined, "analysis_report": result, "followup": "completed"}


def run_writer(state: ResearchPilotState) -> dict[str, Any]:
    """Generate and validate the final report."""
    sources = state.get("sources") or []
    analysis = state.get("analysis_report") or {}
    if state["plan"] and not analysis.get("atomic_facts"):
        raise NoGroundedEvidence("No evidence excerpts matched the cited pages.")

    if not sources:
        raise ValueError(
            "Report generation cannot proceed because no sources were collected."
        )

    if not analysis:
        raise ValueError(
            "Report generation cannot proceed because the analysis is empty."
        )

    try:
        result = writer_agent(
            analysis=analysis,
            sources=sources,
            language=state.get("language", "en"),
            user_query=state["query"],
            plan=state["plan"],
            depth=state["depth"],
            # Only the parent may publish an export after a successful run.
            output_format=None,
        )

        return {"writer_result": result}

    except Exception as exc:
        raise RuntimeError("Writing stage failed.") from exc


def build_graph():
    """Build the complete ResearchPilot workflow."""
    builder = StateGraph(ResearchPilotState)

    builder.add_node("memory_recall", recall_memory)
    builder.add_node("memory_save", save_memory)
    builder.add_node("researcher", run_researcher)
    builder.add_node("analyst", run_analysis)
    builder.add_node("supplement", run_supplement)
    builder.add_node("writer", run_writer)

    builder.add_conditional_edges(
        START,
        lambda state: state["use_memory"],
        {True: "memory_recall", False: "researcher"},
    )
    builder.add_edge("memory_recall", "researcher")
    builder.add_edge("researcher", "analyst")
    builder.add_conditional_edges(
        "analyst",
        lambda state: bool(state["gaps"]),
        {True: "supplement", False: "writer"},
    )
    builder.add_edge("supplement", "writer")
    builder.add_conditional_edges(
        "writer", lambda state: state["use_memory"], {True: "memory_save", False: END}
    )
    builder.add_edge("memory_save", END)

    return builder.compile()


research_pilot_graph = build_graph()


def _execute_graph(
    initial_state: ResearchPilotState,
    on_stage: Callable[[str], None] | None,
) -> dict[str, Any]:
    """Run inside the supervised worker."""
    result = dict(initial_state)
    steps = ["researcher", "analyst", "writer"]
    if initial_state["use_memory"]:
        steps = ["memory_recall", *steps, "memory_save"]
    if on_stage:
        on_stage(steps[0])
    for stage in research_pilot_graph.stream(initial_state, stream_mode="updates"):
        for node, changes in stage.items():
            result.update(changes)
            if node == "analyst" and result["gaps"]:
                steps.insert(steps.index("writer"), "supplement")
            if on_stage and node in steps[:-1]:
                on_stage(steps[steps.index(node) + 1])
    return result


def run_research_pilot(
    query: str,
    language: str | None = None,
    output_format: Literal["markdown", "md"] | None = "markdown",
    output_dir: str = "reports",
    *,
    on_stage: Callable[[str], None] | None = None,
    use_memory: bool = True,
    depth: str = "standard",
) -> dict[str, Any]:
    """Run research, analysis, and report generation."""
    if not query or not query.strip():
        raise ValueError("Research query cannot be empty.")
    if not isinstance(depth, str) or depth not in PROFILES:
        raise ValueError("Unsupported report depth. Choose brief, standard or deep.")

    language = (language or "").strip().lower().replace("_", "-").split("-")[0]
    if language and language not in SUPPORTED_LANGUAGES:
        raise ValueError(f"Unsupported language: {language}")
    if output_format not in {None, "md", "markdown"}:
        raise ValueError("Only Markdown export is supported.")

    initial_state: ResearchPilotState = {
        "query": query.strip(),
        "depth": depth,
        "plan": [],
        "gaps": [],
        "followup": "not_needed",
        "use_memory": use_memory,
        "remembered_sources": [],
        "memory": {"status": "disabled", "matched_reports": 0, "added_sources": 0},
        "language": language,
        "research_output": "",
        "sources": [],
        "analysis_report": {},
        "writer_result": {},
    }

    result = run_isolated(dict(initial_state), on_stage)
    writer_result = result["writer_result"]
    validation = writer_result.get("validation", {})
    if "grounding" in result["analysis_report"]:
        validation["grounding"] = result["analysis_report"]["grounding"]
    if result["plan"]:
        counts = fact_counts(result["plan"], result["analysis_report"]["atomic_facts"])
        assessed = validation.get("factual", {}).get("coverage", [None] * len(counts))
        validation["coverage"] = {
            "followup": result["followup"],
            "target": PROFILES[depth].facts_per_topic,
            "topics": [
                {**topic, "facts": counts[topic["heading"]], "covered": covered}
                for topic, covered in zip(result["plan"], assessed, strict=True)
            ],
        }
    export_path = None
    if output_format is not None:
        try:
            export_path = ReportWritingTools(output_dir=output_dir).export_markdown(
                writer_result["report"]
            )
        except OSError as exc:
            raise RuntimeError("Report export failed.") from exc

    return {
        "query": result["query"],
        "depth": depth,
        "language": result["language"],
        "research_output": result["research_output"],
        "sources": result["sources"],
        "analysis_report": result["analysis_report"],
        "report": writer_result.get("report", ""),
        "citation_registry": writer_result.get("registry", []),
        "validation": validation,
        "report_validated": bool(validation.get("valid")),
        "export_path": export_path,
        "memory": result["memory"],
    }
