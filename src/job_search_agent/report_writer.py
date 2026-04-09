from __future__ import annotations

from collections import Counter

from job_search_agent.schemas import AnalysisResult, NormalizedJob, RLMReportBundle, RankedJob, RunManifest


def write_markdown_report(
    manifest: RunManifest,
    jobs: dict[str, NormalizedJob],
    analyses: dict[str, AnalysisResult],
    rankings: list[RankedJob],
    rlm_report_bundle: RLMReportBundle | None = None,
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
    ]

    if rlm_report_bundle and rlm_report_bundle.final_synthesis.strip():
        lines.extend([
            "## Final RLM Synthesis",
            rlm_report_bundle.final_synthesis.strip(),
            "",
        ])

    lines.extend(["## Top Opportunities"])
    lines.extend(_render_ranked_section(top, jobs, analyses, ranked_lookup, rlm_report_bundle))
    lines.extend(["", "## Stretch but Plausible"])
    lines.extend(_render_ranked_section(stretch, jobs, analyses, ranked_lookup, rlm_report_bundle))
    lines.extend(["", "## Weak Fits"])
    lines.extend(_render_ranked_section(weak, jobs, analyses, ranked_lookup, rlm_report_bundle))

    if rlm_report_bundle and rlm_report_bundle.pairwise_comparisons:
        lines.extend(["", "## Pairwise Comparison Highlights"])
        lines.extend(_render_pairwise_highlights(rlm_report_bundle))

    lines.extend(["", "## Rejected / Skipped Jobs"])
    if rejected_jobs:
        for job in rejected_jobs:
            label = job.job_title or job.source_url
            source_hint = f" | Source: {job.source_url}" if job.source_url else ""
            lines.append(
                f"- {label} | {job.company or 'Unknown company'}{source_hint} | Reasons: {', '.join(job.rejection_reasons)}"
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
    rlm_report_bundle: RLMReportBundle | None,
) -> list[str]:
    if not rankings:
        return ["- None"]
    artifact_lookup = {
        item.job_id: item for item in (rlm_report_bundle.role_artifacts if rlm_report_bundle else [])
    }
    lines: list[str] = []
    for item in rankings:
        job = jobs[item.job_id]
        analysis = analyses[item.job_id]
        artifact = artifact_lookup.get(item.job_id)
        salary = job.salary.raw_text or "Unknown salary"
        lines.append(
            f"- Rank {item.rank}: {job.job_title} at {job.company} | Salary: {salary} | Fit: {analysis.fit_score:.2f} | Recommendation: {analysis.apply_recommendation}"
        )
        lines.append(f"  - Summary: {analysis.narrative_summary}")
        if analysis.strengths:
            lines.append(f"  - Strengths: {'; '.join(analysis.strengths[:3])}")
        if analysis.risks:
            lines.append(f"  - Risks: {'; '.join(analysis.risks[:3])}")
        if artifact is not None:
            lines.append(
                "  - RLM scorecard: "
                f"interview={artifact.interview_probability:.0f}, "
                f"offer_if_interviewed={artifact.offer_probability_if_interviewed:.0f}, "
                f"comp={artifact.long_term_compensation_trajectory:.0f}, "
                f"strategy={artifact.strategic_career_value:.0f}, "
                f"background_fit={artifact.fit_with_background:.0f}, "
                f"mismatch={artifact.real_skill_mismatch_severity:.0f}, "
                f"weighted={artifact.weighted_score:.4f}, source={artifact.source}"
            )
            if artifact.memory.strip():
                lines.append(f"  - Memory: {_compress_text(artifact.memory)}")
    return lines


def _render_pairwise_highlights(rlm_report_bundle: RLMReportBundle) -> list[str]:
    lines: list[str] = []
    for item in rlm_report_bundle.pairwise_comparisons[:5]:
        row_hint = f" (row {item.comparison_row_id})" if item.comparison_row_id else ""
        lines.append(
            f"- {item.left_role_name} vs {item.right_role_name}{row_hint}: {_compress_text(item.comparison_text)}"
        )
    return lines or ["- None"]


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


def _compress_text(text: str, max_len: int = 280) -> str:
    flattened = " ".join(line.strip().lstrip("- ") for line in text.splitlines() if line.strip())
    if len(flattened) <= max_len:
        return flattened
    return flattened[: max_len - 3].rstrip() + "..."
