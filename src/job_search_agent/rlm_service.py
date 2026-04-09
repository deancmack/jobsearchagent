from __future__ import annotations

import hashlib
from typing import Any

from job_search_agent.rlm_adapter import RLMAdapter
from job_search_agent.rlm_supabase_workflow import FinalRankingResult, build_supabase_workflow
from job_search_agent.schemas import AnalysisResult, PairwiseSummary, RLMArtifactSummary, RLMReportBundle


class RLMPipelineService:
    """
    Thin service wrapper so LangGraph can orchestrate RLM in stages while Python
    stays focused on domain logic and Supabase integration.
    """

    def __init__(
        self,
        *,
        adapter: RLMAdapter,
        supabase_client: Any | None = None,
        llm_client: Any | None = None,
        use_supabase_workflow: bool = False,
    ) -> None:
        self.adapter = adapter
        self.supabase_client = supabase_client
        self.llm_client = llm_client
        self.use_supabase_workflow = use_supabase_workflow and supabase_client is not None

    def should_use_supabase_workflow(self) -> bool:
        return self.use_supabase_workflow and self.supabase_client is not None

    def probe_cache_status(
        self,
        *,
        run_id: str,
        normalized_txt: dict[str, str],
        accepted_job_ids: list[str],
        candidate_profile_bundle: str,
    ) -> dict[str, str]:
        if not self.should_use_supabase_workflow() or not self.supabase_client:
            return {job_id: "legacy" for job_id in accepted_job_ids}

        support_fingerprint = self._fingerprint(candidate_profile_bundle)
        status: dict[str, str] = {}
        for job_id in accepted_job_ids:
            role_text = normalized_txt.get(job_id, "")
            role_name = self._extract_role_name(role_text=role_text, fallback_job_id=job_id)
            cache_key = self._build_cache_key(role_name=role_name, role_text=role_text, support_context=candidate_profile_bundle)
            response = (
                self.supabase_client.table("rlm_role_artifact_bundles")
                .select("job_id, cache_key, support_context_fingerprint")
                .eq("job_id", job_id)
                .eq("cache_key", cache_key)
                .limit(1)
                .execute()
            )
            rows = getattr(response, "data", []) or []
            if rows:
                row = rows[0]
                if str(row.get("support_context_fingerprint") or "") == support_fingerprint:
                    status[job_id] = "cached"
                    continue
            status[job_id] = "uncached"
        return status

    def run_db_backed_ranking(self, *, run_id: str, target_job_ids: list[str] | None = None) -> FinalRankingResult:
        if not self.supabase_client:
            raise RuntimeError("Supabase client is required for DB-backed RLM workflow")
        workflow = build_supabase_workflow(
            supabase_client=self.supabase_client,
            llm_client=self.llm_client,
        )
        return workflow.run_role_ranking(run_id=run_id, target_job_ids=target_job_ids)

    def build_analysis_results_from_final_ranking(self, result: FinalRankingResult) -> dict[str, AnalysisResult]:
        analyses: dict[str, AnalysisResult] = {}
        comparison_count = len(result.pairwise_comparisons)
        for artifact in result.role_artifacts:
            narrative_summary = self._compose_narrative_summary(
                artifact=artifact,
                final_synthesis=result.final_synthesis,
                comparison_count=comparison_count,
            )
            analysis = artifact.scorecard.to_analysis_result(
                job_id=artifact.job_id,
                narrative_summary=narrative_summary,
                confidence=artifact.confidence,
            )
            analysis.strengths = self._extract_bullets(artifact.memory, max_items=4)
            analysis.risks = self._extract_bullets(artifact.critique, max_items=4)
            analysis.framing_recommendations = self._extract_bullets(artifact.revision, max_items=4)
            analyses[artifact.job_id] = analysis
        return analyses

    def build_rlm_report_bundle(self, result: FinalRankingResult) -> RLMReportBundle:
        return RLMReportBundle(
            final_synthesis=result.final_synthesis,
            role_artifacts=[
                RLMArtifactSummary(
                    job_id=artifact.job_id,
                    role_name=artifact.role_name,
                    source=artifact.source,
                    weighted_score=artifact.weighted_score,
                    confidence=artifact.confidence,
                    analysis=artifact.analysis,
                    critique=artifact.critique,
                    revision=artifact.revision,
                    memory=artifact.memory,
                    scorecard_text=artifact.scorecard_text,
                    interview_probability=artifact.scorecard.interview_probability,
                    offer_probability_if_interviewed=artifact.scorecard.offer_probability_if_interviewed,
                    long_term_compensation_trajectory=artifact.scorecard.long_term_compensation_trajectory,
                    strategic_career_value=artifact.scorecard.strategic_career_value,
                    fit_with_background=artifact.scorecard.fit_with_background,
                    real_skill_mismatch_severity=artifact.scorecard.real_skill_mismatch_severity,
                )
                for artifact in result.role_artifacts
            ],
            pairwise_comparisons=[
                PairwiseSummary(
                    left_job_id=item.left_job_id,
                    right_job_id=item.right_job_id,
                    left_role_name=item.left_role_name,
                    right_role_name=item.right_role_name,
                    comparison_text=item.comparison_text,
                    comparison_row_id=item.comparison_row_id,
                )
                for item in result.pairwise_comparisons
            ],
        )

    def run_legacy_per_job_analysis(
        self,
        *,
        accepted_job_ids: list[str],
        normalized_txt: dict[str, str],
        candidate_profile_bundle: str,
    ) -> dict[str, AnalysisResult]:
        analyses: dict[str, AnalysisResult] = {}
        for job_id in accepted_job_ids:
            analyses[job_id] = self.adapter.analyze(
                job_id=job_id,
                normalized_job_txt=normalized_txt[job_id],
                candidate_profile_bundle=candidate_profile_bundle,
            )
        return analyses

    def _compose_narrative_summary(self, *, artifact: Any, final_synthesis: str, comparison_count: int) -> str:
        summary_parts = [artifact.revision.strip()]
        if artifact.memory.strip():
            summary_parts.append(f"Memory buffer:\n{artifact.memory.strip()}")
        if comparison_count:
            summary_parts.append(f"Evaluated with {comparison_count} pairwise comparison(s).")
        if final_synthesis.strip():
            summary_parts.append(f"Final synthesis excerpt:\n{final_synthesis[:1200].strip()}")
        return "\n\n".join(part for part in summary_parts if part)

    def _extract_bullets(self, text: str, *, max_items: int = 4) -> list[str]:
        bullets: list[str] = []
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("- "):
                bullets.append(line[2:].strip())
            elif ":" in line and len(line) < 140:
                bullets.append(line.strip())
            if len(bullets) >= max_items:
                break
        return bullets

    def _build_cache_key(self, *, role_name: str, role_text: str, support_context: str) -> str:
        raw = f"{role_name}||{role_text}||{support_context}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def _extract_role_name(self, *, role_text: str, fallback_job_id: str) -> str:
        for line in role_text.splitlines():
            if line.startswith("JOB TITLE:"):
                value = line.split(":", 1)[1].strip()
                return value or fallback_job_id
        return fallback_job_id

    def _fingerprint(self, content: str) -> str:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


__all__ = ["RLMPipelineService"]
