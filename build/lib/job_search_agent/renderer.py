from __future__ import annotations

from job_search_agent.schemas import NormalizedJob


def render_normalized_txt(job: NormalizedJob) -> str:
    if job.validation_status != "accepted":
        raise ValueError("Only accepted normalized jobs can be rendered to TXT")
    return f"""JOB TITLE: {job.job_title}
COMPANY: {job.company}
LOCATION: {job.location}
WORK MODE: {job.work_mode}
JOB TYPE: {job.job_type}
SENIORITY: {job.seniority}

SALARY:
- Present: {job.salary.present}
- Currency: {job.salary.currency}
- Period: {job.salary.period}
- Min: {job.salary.min}
- Max: {job.salary.max}
- Raw: {job.salary.raw_text}
- Notes: {job.salary.notes}

ROLE SUMMARY:
{job.role_summary}

CORE RESPONSIBILITIES:
{_render_list(job.core_responsibilities)}

REQUIRED QUALIFICATIONS:
{_render_list(job.required_qualifications)}

PREFERRED QUALIFICATIONS:
{_render_list(job.preferred_qualifications)}

DOMAIN / INDUSTRY:
{_render_list(job.domain_industry)}

FUNCTIONAL AREAS:
{_render_list(job.functional_areas)}

KEY SIGNALS:
{_render_list(job.key_signals)}

REPORTING LINE:
{job.reporting_line}

TRAVEL REQUIREMENTS:
{job.travel_requirements}

BENEFITS:
{_render_list(job.benefits)}

APPLICATION DEADLINE:
{job.application_deadline}

POSTING DATE:
{job.posting_date}

EMPLOYMENT ELIGIBILITY:
{_render_list(job.employment_eligibility)}

EDUCATION REQUIREMENTS:
{_render_list(job.education_requirements)}

KEYWORDS:
{_render_list(job.keywords)}

RAW SOURCE URL:
{job.source_url}

FINAL URL:
{job.final_url}

EXTRACTION CONFIDENCE:
{job.extraction_confidence}

PARSE WARNINGS:
{_render_list(job.parse_warnings)}

MISSING FIELDS:
{_render_list(job.missing_fields)}
"""


def _render_list(values: list[str]) -> str:
    if not values:
        return "-"
    return "\n".join(f"- {value}" for value in values)
