from __future__ import annotations

from job_search_agent.config import Settings
from job_search_agent.schemas import NormalizedJob


FETCH_FALLBACK_GUIDANCE = (
    "Fetch failed. Copy/paste the full job description into a .txt or .md file and rerun with --pasted-dir <dir>."
)


def validate_job(job: NormalizedJob, settings: Settings) -> NormalizedJob:
    reasons: list[str] = list(job.rejection_reasons)

    if not job.job_title.strip():
        reasons.append("job_title missing or blank")
    if not job.company.strip():
        reasons.append("company missing or blank")
    if not job.location.strip():
        reasons.append("location missing or blank")
    if job.work_mode == "unknown":
        reasons.append("work_mode unknown")
    if not job.salary.present:
        reasons.append("salary missing")
    if not job.salary.raw_text.strip():
        reasons.append("salary.raw_text missing or blank")
    if len(job.role_summary.strip()) < settings.minimum_role_summary_length:
        reasons.append("role_summary missing or too short")
    if len(job.core_responsibilities) < 3:
        reasons.append("core_responsibilities has fewer than 3 items")
    if len(job.required_qualifications) < 2:
        reasons.append("required_qualifications has fewer than 2 items")
    if job.extraction_confidence < settings.minimum_confidence:
        reasons.append("extraction_confidence below threshold")
    if job.raw_text_length < settings.minimum_raw_text_length:
        reasons.append("raw_text_length below threshold")

    if any(reason == "fetch failed" for reason in reasons):
        reasons.append(FETCH_FALLBACK_GUIDANCE)

    job.rejection_reasons = sorted(set(reason for reason in reasons if reason))
    job.validation_status = "accepted" if not job.rejection_reasons else "rejected"
    job.missing_fields = sorted(set(field for field in job.missing_fields if field))
    return job
