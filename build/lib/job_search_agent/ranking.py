from __future__ import annotations

from job_search_agent.schemas import AnalysisResult, RankedJob


def rank_jobs(analyses: dict[str, AnalysisResult]) -> list[RankedJob]:
    sorted_items = sorted(
        analyses.values(),
        key=lambda item: (item.fit_score, item.interview_probability, item.strategic_career_value),
        reverse=True,
    )
    ranked: list[RankedJob] = []
    for index, result in enumerate(sorted_items, start=1):
        composite = round(
            result.fit_score * 100
            + result.interview_probability * 0.3
            + result.strategic_career_value * 2,
            2,
        )
        ranked.append(
            RankedJob(
                rank=index,
                job_id=result.job_id,
                fit_score=result.fit_score,
                interview_probability=result.interview_probability,
                strategic_career_value=result.strategic_career_value,
                composite_score=composite,
            )
        )
    return ranked
