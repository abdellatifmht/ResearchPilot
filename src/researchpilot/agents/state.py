"""State shared by the ResearchPilot graph and its memory nodes."""

from typing import Any, TypedDict


class ResearchPilotState(TypedDict):
    query: str
    depth: str
    plan: list[dict[str, str]]
    gaps: list[dict[str, str]]
    followup: str
    language: str
    research_output: str
    sources: list[dict[str, Any]]
    analysis_report: dict[str, Any]
    writer_result: dict[str, Any]
    use_memory: bool
    remembered_sources: list[dict[str, str]]
    memory: dict[str, Any]
