"""Pydantic v2 API schemas for TrialScope Delaware v2."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=4000)


class SearchFilters(BaseModel):
    states: list[str] = Field(default_factory=list)
    recruiting_only: bool = False
    de_only: bool = False
    cancer_types: list[str] = Field(default_factory=list)
    biomarkers: list[str] = Field(default_factory=list)
    phases: list[str] = Field(default_factory=list)
    pediatric_only: bool = False
    zip_code: Optional[str] = None
    max_miles: Optional[float] = Field(default=None, ge=1, le=500)


class AskRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=1200)
    history: list[ChatMessage] = Field(default_factory=list, max_length=12)
    filters: Optional[SearchFilters] = None
    top_k: int = Field(default=8, ge=3, le=15)


class SourceCitation(BaseModel):
    type: Literal["trial", "pubmed", "fda", "epidemiology"]
    id: str
    label: str
    title: str
    section: str = ""
    score: float = 0.0
    url: str = ""
    status: Optional[str] = None
    has_de_site: bool = False
    verified_in_answer: bool = False


class TrialSummaryCard(BaseModel):
    nct_id: str
    title: str
    status: str
    phase: str
    cancer_categories: list[str] = Field(default_factory=list)
    biomarkers: list[str] = Field(default_factory=list)
    has_de_site: bool = False
    de_counties: list[str] = Field(default_factory=list)
    states: list[str] = Field(default_factory=list)
    nearest_site: Optional[str] = None
    top_sites: list[str] = Field(default_factory=list)
    distance_miles: Optional[float] = None
    sponsor: str = ""
    enrollment: int = 0
    last_updated: str = ""
    is_pediatric: bool = False
    score: Optional[float] = None
    url: str = ""
    checked_live: bool = False
    checked_live_at: Optional[str] = None
    de_site_status: str = ""
    why_stopped: str = ""
    central_contacts: list[dict[str, Any]] = Field(default_factory=list)
    from_live_search: bool = False


class GroundingReport(BaseModel):
    provider: str
    model: str
    cited_ids: list[str] = Field(default_factory=list)
    verified_ids: list[str] = Field(default_factory=list)
    unverified_ids: list[str] = Field(default_factory=list)
    citation_precision: float = 1.0
    safety_note: str = ""
    checked_live: bool = False
    checked_live_at: Optional[str] = None
    live_status_note: str = ""
    snapshot_date: Optional[str] = None


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceCitation] = Field(default_factory=list)
    trial_cards: list[TrialSummaryCard] = Field(default_factory=list)
    grounding: GroundingReport
    retrieval_time_ms: float
    total_time_s: float
    query_expanded: Optional[str] = None
    disclaimer: str = (
        "TrialScope Delaware is an informational research navigator, not medical advice. "
        "Always confirm trial eligibility and treatment decisions with your oncology care team."
    )


class PatientProfile(BaseModel):
    cancer_type: str = Field(..., min_length=2)
    stage: Optional[str] = None
    biomarkers: list[str] = Field(default_factory=list)
    age: Optional[int] = Field(default=None, ge=0, le=120)
    sex: Optional[Literal["FEMALE", "MALE", "ALL"]] = "ALL"
    ecog: Optional[int] = Field(default=None, ge=0, le=4)
    prior_treatments: list[str] = Field(default_factory=list)
    zip_code: str = Field(default="19713", max_length=10)
    max_miles: float = Field(default=60.0, ge=5, le=300)
    include_active_not_recruiting: bool = False
    include_pediatric: bool = False
    de_only: bool = False
    include_needs_review: bool = False
    limit: int = Field(default=20, ge=1, le=50)


class CriterionCheck(BaseModel):
    criterion: str
    status: Literal["pass", "review", "warn", "fail"]
    detail: str
    evidence: str = ""


class MatchedTrial(BaseModel):
    trial: TrialSummaryCard
    match_score: int
    overall_fit: Literal["strong_match", "possible_match", "needs_review"]
    checks: list[CriterionCheck]
    questions_for_doctor: list[str]


class MatchResponse(BaseModel):
    profile_summary: dict[str, Any]
    total_candidates_screened: int
    hidden_review_count: int = 0
    dropped_closed_count: int = 0
    checked_live: bool = False
    checked_live_at: Optional[str] = None
    live_status_note: str = ""
    snapshot_date: Optional[str] = None
    matches: list[MatchedTrial]
    disclaimer: str
