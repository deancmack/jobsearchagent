from __future__ import annotations

import re
from abc import ABC, abstractmethod
from pathlib import Path

from job_search_agent.schemas import AnalysisResult


class RLMAdapter(ABC):
    @abstractmethod
    def analyze(
        self,
        *,
        job_id: str,
        normalized_job_txt: str,
        candidate_profile_bundle: str,
        strategy_notes: str | None = None,
        user_preferences: str | None = None,
    ) -> AnalysisResult:
        raise NotImplementedError


class StubRLMAdapter(RLMAdapter):
    def analyze(
        self,
        *,
        job_id: str,
        normalized_job_txt: str,
        candidate_profile_bundle: str,
        strategy_notes: str | None = None,
        user_preferences: str | None = None,
    ) -> AnalysisResult:
        job_tokens = _tokenize(normalized_job_txt)
        profile_tokens = _tokenize(candidate_profile_bundle)
        overlap = sorted(job_tokens & profile_tokens)
        overlap_count = len(overlap)
        fit_score = round(min(0.35 + overlap_count * 0.03, 0.95), 2)
        interview_probability = min(25 + overlap_count * 5, 85)
        offer_probability = min(20 + overlap_count * 4, 75)
        strategic_value = min(3 + overlap_count // 4, 10)
        background_fit = min(3 + overlap_count // 3, 10)
        mismatch = max(1, 8 - overlap_count // 3)

        recommendation = "do_not_apply"
        if fit_score >= 0.78:
            recommendation = "apply_now"
        elif fit_score >= 0.6:
            recommendation = "tailor_then_apply"

        strengths = [f"Keyword overlap on {token}" for token in overlap[:5]] or ["Role appears directionally aligned"]
        risks = [
            "Stub analysis uses keyword overlap rather than a live model",
            "Review the normalized job before taking action",
        ]
        framing = [
            "Lead with the strongest domain overlap",
            "Translate prior outcomes into the job's stated responsibilities",
        ]
        summary = (
            f"Deterministic stub analysis found {overlap_count} overlapping signals between the job and the candidate profile."
        )
        return AnalysisResult(
            job_id=job_id,
            fit_score=fit_score,
            interview_probability=interview_probability,
            offer_probability_if_interviewed=offer_probability,
            compensation_trajectory=min(3 + overlap_count // 5, 10),
            strategic_career_value=strategic_value,
            background_fit=background_fit,
            mismatch_severity=mismatch,
            strengths=strengths,
            risks=risks,
            framing_recommendations=framing,
            apply_recommendation=recommendation,
            narrative_summary=summary,
            confidence=0.62,
        )


def load_candidate_profile_bundle(profile_dir: Path) -> str:
    if not profile_dir.exists():
        return ""
    chunks: list[str] = []
    for path in sorted(profile_dir.glob("*")):
        if path.is_file():
            chunks.append(path.read_text(encoding="utf-8"))
    return "\n\n".join(chunks)


def _tokenize(text: str) -> set[str]:
    return {token for token in re.findall(r"[a-zA-Z]{4,}", text.lower())}
