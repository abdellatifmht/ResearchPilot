"""Structured responses shared by the language models and their tools."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Topic(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    heading: str = Field(min_length=1, max_length=120)
    question: str = Field(min_length=1, max_length=300)


class ResearchPlan(BaseModel):
    topics: list[Topic] = Field(min_length=1)


class SourceSummary(BaseModel):
    """Summary of one source."""

    source_url: str
    summary: str
    source_id: str = Field(
        default="",
        description="Stable registry id such as S1, filled by the pipeline.",
    )


class AtomicFact(BaseModel):
    """A single independently verifiable claim."""

    statement: str
    category: str = Field(
        min_length=1,
        description=(
            "Short, reusable thematic category used to group related facts "
            "when building report sections."
        ),
    )
    source_urls: list[str] = Field(default_factory=list)
    evidence: str = Field(
        description="One contiguous verbatim excerpt in the source language, including enough context to check the claim."
    )
    source_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Stable registry ids (S1, S2, ...) for the sources supporting this fact."
        ),
    )
    confidence: Literal["high", "medium", "low"] = Field(
        default="medium",
        description="How strongly the supplied evidence supports the statement.",
    )


class Contradiction(BaseModel):
    """A disagreement or inconsistency between sources."""

    claim: str
    source_a_url: str
    source_a_position: str
    source_b_url: str
    source_b_position: str
    explanation: str
    source_a_id: str = ""
    source_b_id: str = ""


class AnalysisReport(BaseModel):
    """Structured output produced by the analysis agent."""

    source_summaries: list[SourceSummary]
    atomic_facts: list[AtomicFact]
    contradictions: list[Contradiction]


class GroundingSummary(BaseModel):
    """Counts computed locally after the model has returned its proposals."""

    kept_facts: int
    discarded_facts: int
    removed_attributions: int


class GroundedAnalysis(AnalysisReport):
    grounding: GroundingSummary


class _DraftModel(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class ReportParagraph(_DraftModel):
    """A report paragraph and the source ids supporting it."""

    text: str = Field(min_length=1)
    source_ids: list[str] = Field(
        default_factory=list,
        description=("Stable source ids such as S1 or S2. Prefer these over URLs."),
    )
    source_urls: list[str] = Field(
        default_factory=list,
        description="Legacy URL citations; prefer source_ids.",
    )


class ReportSection(_DraftModel):
    """A thematic section in the report."""

    heading: str = Field(min_length=1)
    paragraphs: list[ReportParagraph] = Field(min_length=1)


class ReportOverview(_DraftModel):
    """Opening and closing text synthesized from the drafted sections."""

    title: str = Field(min_length=1)
    introduction: str = Field(min_length=1)
    conclusion: str = Field(min_length=1)


class ReportDraft(ReportOverview):
    sections: list[ReportSection] = Field(min_length=1)


class ClaimAssessment(BaseModel):
    """Assessment of one factual paragraph."""

    claim_index: int = Field(ge=0)
    supported: bool
    reason: str = ""
    topic_indices: list[int] | None = None


class FactualValidationReport(BaseModel):
    """Structured result returned by the factual validator."""

    assessments: list[ClaimAssessment] = Field(default_factory=list)
    scope_alignment: bool | None = None
    scope_comment: str = ""
