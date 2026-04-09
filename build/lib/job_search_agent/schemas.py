from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


WorkMode = Literal["onsite", "hybrid", "remote", "unknown"]
ValidationStatus = Literal["accepted", "rejected"]
JobType = Literal["full-time", "part-time", "contract", "temporary", "internship", "unknown"]
SalaryPeriod = Literal["year", "hour", "month", "unknown"]
ApplyRecommendation = Literal["apply_now", "tailor_then_apply", "do_not_apply"]


class SalaryInfo(BaseModel):
    present: bool
    currency: str | None = None
    period: SalaryPeriod = "unknown"
    min: float | None = None
    max: float | None = None
    raw_text: str = ""
    notes: str | None = None


class FetchMetadata(BaseModel):
    source_url: str
    fetched_at: datetime
    http_status: int | None = None
    final_url: str | None = None
    fetch_method: str = "requests_get"
    fetch_success: bool
    fetch_error: str | None = None


class NormalizedJob(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    job_id: str
    run_id: str
    source_url: str
    final_url: str | None
    fetched_at: datetime
    job_title: str = ""
    company: str = ""
    location: str = ""
    work_mode: WorkMode = "unknown"
    job_type: JobType | str | None = "unknown"
    seniority: str | None = None
    salary: SalaryInfo = Field(default_factory=lambda: SalaryInfo(present=False))
    role_summary: str = ""
    core_responsibilities: list[str] = Field(default_factory=list)
    required_qualifications: list[str] = Field(default_factory=list)
    preferred_qualifications: list[str] = Field(default_factory=list)
    domain_industry: list[str] = Field(default_factory=list)
    functional_areas: list[str] = Field(default_factory=list)
    key_signals: list[str] = Field(default_factory=list)
    reporting_line: str | None = None
    travel_requirements: str | None = None
    benefits: list[str] = Field(default_factory=list)
    application_deadline: str | None = None
    posting_date: str | None = None
    employment_eligibility: list[str] = Field(default_factory=list)
    education_requirements: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    source_type: str | None = None
    extraction_confidence: float = 0.0
    parse_warnings: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    validation_status: ValidationStatus = "rejected"
    rejection_reasons: list[str] = Field(default_factory=list)
    dedupe_fingerprint: str
    raw_text_length: int = 0


class AnalysisResult(BaseModel):
    job_id: str
    fit_score: float
    interview_probability: int
    offer_probability_if_interviewed: int
    compensation_trajectory: int
    strategic_career_value: int
    background_fit: int
    mismatch_severity: int
    strengths: list[str]
    risks: list[str]
    framing_recommendations: list[str]
    apply_recommendation: ApplyRecommendation
    narrative_summary: str
    confidence: float


class JobRuntimeState(BaseModel):
    job_id: str
    url: str
    status: Literal["ingested", "fetched", "extracted", "normalized", "accepted", "rejected", "analyzed", "failed"]
    raw_path: str | None = None
    clean_text_path: str | None = None
    normalized_json_path: str | None = None
    normalized_txt_path: str | None = None
    analysis_path: str | None = None
    rejection_reasons: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class RunManifest(BaseModel):
    run_id: str
    input_urls: list[str]
    accepted_job_ids: list[str]
    rejected_job_ids: list[str]
    started_at: datetime
    completed_at: datetime | None = None
    report_paths: list[str] = Field(default_factory=list)


class RankedJob(BaseModel):
    rank: int
    job_id: str
    fit_score: float
    interview_probability: int
    strategic_career_value: int
    composite_score: float
