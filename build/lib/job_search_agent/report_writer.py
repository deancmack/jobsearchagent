from __future__ import annotations

from collections import Counter

from job_search_agent.schemas import AnalysisResult, NormalizedJob, RankedJob, RunManifest


def write_markdown_report(
    manifest: RunManifest,
    jobs: dict[str, NormalizedJob],
    analyses: dict[str, AnalysisResult],
    rankings: list[RankedJob],
) -> str:
    ranked_lookup = {item.job_id: item for item in rankings}
    top, stretch, weak = _partition_jobs(rankings)
    accepted_jobs = [jobs[item.job_id] for item in rankings if item.job_id in jobs]
    rejected_jobs = [job for job in jobs.values() if job.validation_status == "rejected"]

    lines = [
        f"# Daily Job Report: {manifest.run_id}",
        "",
        f"- Accepted jobs: {len(manifest.accepted_job_ids)}",
        f"- Rejected jobs: {len(manifest.rejected_job_ids)}",
        "",
        "## Top Opportunities",
    ]
    lines.extend(_render_ranked_section(top, jobs, analyses, ranked_lookup))
    lines.extend(["", "## Stretch but Plausible"])
    lines.extend(_render_ranked_section(stretch, jobs, analyses, ranked_lookup))
    lines.extend(["", "## Weak Fits"])
    lines.extend(_render_ranked_section(weak, jobs, analyses, ranked_lookup))
    lines.extend(["", "## Rejected / Skipped Jobs"])
    if rejected_jobs:
        for job in rejected_jobs:
            lines.append(
                f"- {job.job_title or job.source_url} | {job.company or 'Unknown company'} | Reasons: {', '.join(job.rejection_reasons)}"
            )
    else:
        lines.append("- None")
    lines.extend(["", "## Pattern Summary"])
    lines.extend(_render_pattern_summary(accepted_jobs))
    return "\n".join(lines) + "\n"


def _partition_jobs(rankings: list[RankedJob]) -> tuple[list[RankedJob], list[RankedJob], list[RankedJob]]:
    top: list[RankedJob] = []
    stretch: list[RankedJob] = []
    weak: list[RankedJob] = []
    for item in rankings:
        if item.fit_score >= 0.78:
            top.append(item)
        elif item.fit_score >= 0.6:
            stretch.append(item)
        else:
            weak.append(item)
    return top, stretch, weak


def _render_ranked_section(
    rankings: list[RankedJob],
    jobs: dict[str, NormalizedJob],
    analyses: dict[str, AnalysisResult],
    ranked_lookup: dict[str, RankedJob],
) -> list[str]:
    if not rankings:
        return ["- None"]
    lines: list[str] = []
    for item in rankings:
        job = jobs[item.job_id]
        analysis = analyses[item.job_id]
        salary = job.salary.raw_text or "Unknown salary"
        lines.append(
            f"- Rank {item.rank}: {job.job_title} at {job.company} | Salary: {salary} | Fit: {analysis.fit_score:.2f} | Recommendation: {analysis.apply_recommendation} | Rationale: {analysis.narrative_summary}"
        )
    return lines


def _render_pattern_summary(accepted_jobs: list[NormalizedJob]) -> list[str]:
    if not accepted_jobs:
        return ["- No accepted jobs were analyzed, so no cross-job pattern summary is available."]

    keyword_counter: Counter[str] = Counter()
    function_counter: Counter[str] = Counter()
    salaries: list[float] = []
    for job in accepted_jobs:
        keyword_counter.update(job.keywords)
        function_counter.update(job.functional_areas)
        if job.salary.min:
            salaries.append(job.salary.min)
        if job.salary.max:
            salaries.append(job.salary.max)

    common_keywords = ", ".join(term for term, _ in keyword_counter.most_common(5)) or "No dominant keywords"
    common_functions = ", ".join(term for term, _ in function_counter.most_common(5)) or "No dominant function areas"
    salary_summary = "No salary clustering available"
    if salaries:
        salary_summary = f"Observed salary range spans approximately {int(min(salaries)):,} to {int(max(salaries)):,}."

    return [
        f"- Recurring skill demands: {common_keywords}.",
        f"- Dominant function areas: {common_functions}.",
        f"- Salary clustering: {salary_summary}",
    ]
