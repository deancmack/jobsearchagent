from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol, Sequence, cast

from pydantic import BaseModel, Field

from job_search_agent.schemas import AnalysisResult, ApplyRecommendation


DEFAULT_SYSTEM_PROMPT = (
    "You are an expert job-search strategist and candidate-role fit evaluator. "
    "Be concrete, calibrated, and explicit about uncertainty. "
    "Distinguish true skill mismatch from resume-framing or signaling gaps."
)


class ContextDocument(BaseModel):
    document_id: str
    name: str
    content: str
    kind: str = "support"
    metadata: dict[str, Any] = Field(default_factory=dict)


class RoleDocument(BaseModel):
    job_id: str
    name: str
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class ContextBundle(BaseModel):
    support_documents: list[ContextDocument] = Field(default_factory=list)
    role_documents: list[RoleDocument] = Field(default_factory=list)

    def build_support_context(self) -> str:
        parts: list[str] = []
        for doc in sorted(self.support_documents, key=lambda item: item.name):
            parts.append(f"### {doc.name}\n{doc.content}")
        return "\n\n".join(parts)


class RoleScorecard(BaseModel):
    interview_probability: float = 0.0
    offer_probability_if_interviewed: float = 0.0
    long_term_compensation_trajectory: float = 0.0
    strategic_career_value: float = 0.0
    fit_with_background: float = 0.0
    real_skill_mismatch_severity: float = 0.0

    def weighted_score(self) -> float:
        interview = self.interview_probability / 100
        offer = self.offer_probability_if_interviewed / 100
        compensation = self.long_term_compensation_trajectory / 10
        strategic = self.strategic_career_value / 10
        fit = self.fit_with_background / 10
        mismatch = self.real_skill_mismatch_severity / 10
        return (
            interview * 0.25
            + offer * 0.20
            + compensation * 0.20
            + strategic * 0.18
            + fit * 0.17
            - mismatch * 0.20
        )

    def to_analysis_result(self, *, job_id: str, narrative_summary: str, confidence: float) -> AnalysisResult:
        recommendation: ApplyRecommendation = "do_not_apply"
        weighted = self.weighted_score()
        if weighted >= 0.78:
            recommendation = "apply_now"
        elif weighted >= 0.60:
            recommendation = "tailor_then_apply"

        return AnalysisResult(
            job_id=job_id,
            fit_score=round(max(0.0, min(weighted, 1.0)), 4),
            interview_probability=int(round(self.interview_probability)),
            offer_probability_if_interviewed=int(round(self.offer_probability_if_interviewed)),
            compensation_trajectory=int(round(self.long_term_compensation_trajectory)),
            strategic_career_value=int(round(self.strategic_career_value)),
            background_fit=int(round(self.fit_with_background)),
            mismatch_severity=int(round(self.real_skill_mismatch_severity)),
            strengths=[],
            risks=[],
            framing_recommendations=[],
            apply_recommendation=recommendation,
            narrative_summary=narrative_summary,
            confidence=confidence,
        )


class ArtifactRowReference(BaseModel):
    row_id: str
    artifact_type: str
    table_name: str = "rlm_role_artifacts"


class RoleEvaluationArtifacts(BaseModel):
    job_id: str
    role_name: str
    cache_key: str
    support_context_fingerprint: str
    analysis: str
    critique: str
    revision: str
    memory: str
    scorecard_text: str
    scorecard: RoleScorecard
    weighted_score: float
    confidence: float = 0.0
    artifact_rows: list[ArtifactRowReference] = Field(default_factory=list)
    source: str = "fresh"


class PairwiseComparison(BaseModel):
    left_job_id: str
    right_job_id: str
    left_role_name: str
    right_role_name: str
    left_artifact_row_ids: list[str] = Field(default_factory=list)
    right_artifact_row_ids: list[str] = Field(default_factory=list)
    comparison_text: str
    comparison_row_id: str | None = None


class FinalRankingResult(BaseModel):
    final_synthesis: str
    role_artifacts: list[RoleEvaluationArtifacts]
    pairwise_comparisons: list[PairwiseComparison]


class LLMCompletionClient(Protocol):
    def complete(
        self,
        *,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 8096,
        metadata: dict[str, Any] | None = None,
    ) -> str: ...


class ContextRepository(Protocol):
    def load_context_bundle(self, *, run_id: str) -> ContextBundle: ...


class WorkflowRepository(Protocol):
    def get_cached_role_artifacts(self, *, cache_key: str, job_id: str) -> RoleEvaluationArtifacts | None: ...

    def create_role_artifact_row(
        self,
        *,
        run_id: str,
        job_id: str,
        role_name: str,
        cache_key: str,
        artifact_type: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> ArtifactRowReference: ...

    def upsert_role_artifact_bundle(self, *, run_id: str, artifact: RoleEvaluationArtifacts) -> None: ...

    def save_pairwise_comparison(self, *, run_id: str, comparison: PairwiseComparison) -> str | None: ...

    def save_final_ranking(self, *, run_id: str, result: FinalRankingResult) -> None: ...


@dataclass(slots=True)
class SupabaseTableNames:
    context_documents: str = "rlm_context_documents"
    role_documents: str = "rlm_role_documents"
    role_artifacts: str = "rlm_role_artifacts"
    role_artifact_bundles: str = "rlm_role_artifact_bundles"
    pairwise_comparisons: str = "rlm_pairwise_comparisons"
    final_rankings: str = "rlm_final_rankings"


class SupabaseContextRepository:
    """
    Supabase-backed reader for support context and job descriptions.

    Expected source tables:
    - rlm_context_documents(run_id, document_id, name, content, kind, metadata)
    - rlm_role_documents(run_id, job_id, name, content, metadata)
    """

    def __init__(self, supabase_client: Any, *, tables: SupabaseTableNames | None = None) -> None:
        self.supabase_client = supabase_client
        self.tables = tables or SupabaseTableNames()

    def load_context_bundle(self, *, run_id: str) -> ContextBundle:
        support_response = (
            self.supabase_client.table(self.tables.context_documents)
            .select("document_id, name, content, kind, metadata")
            .eq("run_id", run_id)
            .order("name")
            .execute()
        )
        role_response = (
            self.supabase_client.table(self.tables.role_documents)
            .select("job_id, name, content, metadata")
            .eq("run_id", run_id)
            .order("name")
            .execute()
        )

        support_rows = _response_rows(support_response)
        role_rows = _response_rows(role_response)

        return ContextBundle(
            support_documents=[
                ContextDocument(
                    document_id=str(row["document_id"]),
                    name=str(row.get("name") or row["document_id"]),
                    content=str(row.get("content") or ""),
                    kind=str(row.get("kind") or "support"),
                    metadata=_as_dict(row.get("metadata")),
                )
                for row in support_rows
            ],
            role_documents=[
                RoleDocument(
                    job_id=str(row["job_id"]),
                    name=str(row.get("name") or row["job_id"]),
                    content=str(row.get("content") or ""),
                    metadata=_as_dict(row.get("metadata")),
                )
                for row in role_rows
            ],
        )


class SupabaseWorkflowRepository:
    """
    Supabase-backed persistence boundary.

    The important model is append-oriented tables, not per-run databases or per-job
    JSON files. Each workflow execution adds rows to long-lived tables such as:
    - rlm_role_artifacts
    - rlm_role_artifact_bundles
    - rlm_pairwise_comparisons
    - rlm_final_rankings
    """

    def __init__(self, supabase_client: Any, *, tables: SupabaseTableNames | None = None) -> None:
        self.supabase_client = supabase_client
        self.tables = tables or SupabaseTableNames()

    def get_cached_role_artifacts(self, *, cache_key: str, job_id: str) -> RoleEvaluationArtifacts | None:
        response = (
            self.supabase_client.table(self.tables.role_artifact_bundles)
            .select("*")
            .eq("cache_key", cache_key)
            .eq("job_id", job_id)
            .order("created_at", desc=True)
            .limit(1)
            .execute()
        )
        rows = _response_rows(response)
        if not rows:
            return None
        return self._bundle_row_to_model(rows[0])

    def create_role_artifact_row(
        self,
        *,
        run_id: str,
        job_id: str,
        role_name: str,
        cache_key: str,
        artifact_type: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> ArtifactRowReference:
        payload = {
            "run_id": run_id,
            "job_id": job_id,
            "role_name": role_name,
            "cache_key": cache_key,
            "artifact_type": artifact_type,
            "content": content,
            "metadata": metadata or {},
        }
        response = self.supabase_client.table(self.tables.role_artifacts).insert(payload).execute()
        row = _require_single_row(response, self.tables.role_artifacts)
        return ArtifactRowReference(
            row_id=str(row["id"]),
            artifact_type=str(row.get("artifact_type") or artifact_type),
            table_name=self.tables.role_artifacts,
        )

    def upsert_role_artifact_bundle(self, *, run_id: str, artifact: RoleEvaluationArtifacts) -> None:
        payload = {
            "run_id": run_id,
            "job_id": artifact.job_id,
            "role_name": artifact.role_name,
            "cache_key": artifact.cache_key,
            "support_context_fingerprint": artifact.support_context_fingerprint,
            "analysis": artifact.analysis,
            "critique": artifact.critique,
            "revision": artifact.revision,
            "memory": artifact.memory,
            "scorecard_text": artifact.scorecard_text,
            "scorecard_json": artifact.scorecard.model_dump(mode="json"),
            "weighted_score": artifact.weighted_score,
            "confidence": artifact.confidence,
            "artifact_rows_json": [row.model_dump(mode="json") for row in artifact.artifact_rows],
            "source": artifact.source,
        }
        (
            self.supabase_client.table(self.tables.role_artifact_bundles)
            .upsert(payload, on_conflict="cache_key,job_id")
            .execute()
        )

    def save_pairwise_comparison(self, *, run_id: str, comparison: PairwiseComparison) -> str | None:
        payload = {
            "run_id": run_id,
            "left_job_id": comparison.left_job_id,
            "right_job_id": comparison.right_job_id,
            "left_role_name": comparison.left_role_name,
            "right_role_name": comparison.right_role_name,
            "left_artifact_row_ids": comparison.left_artifact_row_ids,
            "right_artifact_row_ids": comparison.right_artifact_row_ids,
            "comparison_text": comparison.comparison_text,
        }
        response = self.supabase_client.table(self.tables.pairwise_comparisons).insert(payload).execute()
        rows = _response_rows(response)
        if not rows:
            return None
        return str(rows[0]["id"])

    def save_final_ranking(self, *, run_id: str, result: FinalRankingResult) -> None:
        payload = {
            "run_id": run_id,
            "final_synthesis": result.final_synthesis,
            "role_artifacts_json": [artifact.model_dump(mode="json") for artifact in result.role_artifacts],
            "pairwise_comparisons_json": [comparison.model_dump(mode="json") for comparison in result.pairwise_comparisons],
            "top_job_ids": [artifact.job_id for artifact in result.role_artifacts[:6]],
        }
        self.supabase_client.table(self.tables.final_rankings).insert(payload).execute()

    def _bundle_row_to_model(self, row: dict[str, Any]) -> RoleEvaluationArtifacts:
        scorecard_json = _as_dict(row.get("scorecard_json"))
        artifact_rows_json = row.get("artifact_rows_json") or []
        return RoleEvaluationArtifacts(
            job_id=str(row["job_id"]),
            role_name=str(row.get("role_name") or row["job_id"]),
            cache_key=str(row["cache_key"]),
            support_context_fingerprint=str(row.get("support_context_fingerprint") or ""),
            analysis=str(row.get("analysis") or ""),
            critique=str(row.get("critique") or ""),
            revision=str(row.get("revision") or ""),
            memory=str(row.get("memory") or ""),
            scorecard_text=str(row.get("scorecard_text") or ""),
            scorecard=RoleScorecard.model_validate(scorecard_json or {}),
            weighted_score=float(row.get("weighted_score") or 0.0),
            confidence=float(row.get("confidence") or 0.0),
            artifact_rows=[ArtifactRowReference.model_validate(item) for item in cast(list[dict[str, Any]], artifact_rows_json)],
            source=str(row.get("source") or "cache"),
        )


class RLMSupabaseWorkflow:
    """
    Faithful DB-backed port of the ranking flow in `rlm_claudecode.py`.

    Sequence:
    1. load support context + role docs
    2. for each role: cache lookup -> analyze -> critique -> revise -> memory -> scorecard
    3. persist each per-role artifact as DB rows
    4. run pairwise comparisons across the created/reused per-role artifact rows
    5. recursively reduce all role analyses + memories + comparisons into a final synthesis
    """

    def __init__(
        self,
        *,
        context_repository: ContextRepository,
        workflow_repository: WorkflowRepository,
        llm_client: LLMCompletionClient,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        recursive_group_size: int = 3,
    ) -> None:
        self.context_repository = context_repository
        self.workflow_repository = workflow_repository
        self.llm_client = llm_client
        self.system_prompt = system_prompt
        self.recursive_group_size = recursive_group_size

    def run_role_ranking(self, *, run_id: str, target_job_ids: Sequence[str] | None = None) -> FinalRankingResult:
        bundle = self.context_repository.load_context_bundle(run_id=run_id)
        support_context = bundle.build_support_context()

        if not bundle.role_documents:
            return FinalRankingResult(
                final_synthesis="No role documents found for this run.",
                role_artifacts=[],
                pairwise_comparisons=[],
            )

        target_job_id_set = set(target_job_ids or [])
        analyze_all = not target_job_id_set

        role_artifacts: list[RoleEvaluationArtifacts] = []
        for role in bundle.role_documents:
            if analyze_all or role.job_id in target_job_id_set:
                artifact = self._get_or_create_role_artifacts(
                    run_id=run_id,
                    role=role,
                    support_context=support_context,
                )
            else:
                artifact = self._load_cached_role_artifacts_or_fallback(
                    run_id=run_id,
                    role=role,
                    support_context=support_context,
                )
            role_artifacts.append(artifact)

        pairwise_comparisons = self._build_pairwise_comparisons(
            run_id=run_id,
            role_artifacts=role_artifacts,
        )
        final_synthesis = self._synthesize_final_ranking(
            role_artifacts=role_artifacts,
            pairwise_comparisons=pairwise_comparisons,
        )

        result = FinalRankingResult(
            final_synthesis=final_synthesis,
            role_artifacts=sorted(role_artifacts, key=lambda item: item.weighted_score, reverse=True),
            pairwise_comparisons=pairwise_comparisons,
        )
        self.workflow_repository.save_final_ranking(run_id=run_id, result=result)
        return result

    def _get_or_create_role_artifacts(
        self,
        *,
        run_id: str,
        role: RoleDocument,
        support_context: str,
    ) -> RoleEvaluationArtifacts:
        cache_key = self._cache_key(role_name=role.name, role_text=role.content, support_context=support_context)
        cached = self.workflow_repository.get_cached_role_artifacts(cache_key=cache_key, job_id=role.job_id)
        if cached is not None:
            cached.source = "cache"
            return cached

        artifact = self._evaluate_role_with_refinement(
            run_id=run_id,
            role=role,
            support_context=support_context,
            cache_key=cache_key,
        )
        self.workflow_repository.upsert_role_artifact_bundle(run_id=run_id, artifact=artifact)
        return artifact

    def _load_cached_role_artifacts_or_fallback(
        self,
        *,
        run_id: str,
        role: RoleDocument,
        support_context: str,
    ) -> RoleEvaluationArtifacts:
        cache_key = self._cache_key(role_name=role.name, role_text=role.content, support_context=support_context)
        cached = self.workflow_repository.get_cached_role_artifacts(cache_key=cache_key, job_id=role.job_id)
        if cached is not None:
            cached.source = "cache"
            return cached
        return self._get_or_create_role_artifacts(
            run_id=run_id,
            role=role,
            support_context=support_context,
        )

    def _evaluate_role_with_refinement(
        self,
        *,
        run_id: str,
        role: RoleDocument,
        support_context: str,
        cache_key: str,
    ) -> RoleEvaluationArtifacts:
        full_text = self._compose_role_context(role=role, support_context=support_context)
        question = self._fit_evaluation_question()
        support_context_fingerprint = self._support_context_fingerprint(support_context)
        artifact_rows: list[ArtifactRowReference] = []

        analysis = self.analyze_text(question=question, text=full_text, label=role.name, job_id=role.job_id)
        artifact_rows.append(
            self.workflow_repository.create_role_artifact_row(
                run_id=run_id,
                job_id=role.job_id,
                role_name=role.name,
                cache_key=cache_key,
                artifact_type="analysis",
                content=analysis,
                metadata={"stage": "analyze", "support_context_fingerprint": support_context_fingerprint},
            )
        )

        critique = self.critique_analysis(question=question, analysis=analysis, label=role.name, job_id=role.job_id)
        artifact_rows.append(
            self.workflow_repository.create_role_artifact_row(
                run_id=run_id,
                job_id=role.job_id,
                role_name=role.name,
                cache_key=cache_key,
                artifact_type="critique",
                content=critique,
                metadata={"stage": "critique", "depends_on": [artifact_rows[-1].row_id]},
            )
        )

        revision = self.revise_analysis(
            question=question,
            analysis=analysis,
            critique=critique,
            label=role.name,
            job_id=role.job_id,
        )
        artifact_rows.append(
            self.workflow_repository.create_role_artifact_row(
                run_id=run_id,
                job_id=role.job_id,
                role_name=role.name,
                cache_key=cache_key,
                artifact_type="revision",
                content=revision,
                metadata={
                    "stage": "revise",
                    "depends_on": [artifact_rows[0].row_id, artifact_rows[1].row_id],
                },
            )
        )

        memory = self.extract_role_memory(role_name=role.name, role_block=revision, job_id=role.job_id)
        artifact_rows.append(
            self.workflow_repository.create_role_artifact_row(
                run_id=run_id,
                job_id=role.job_id,
                role_name=role.name,
                cache_key=cache_key,
                artifact_type="memory",
                content=memory,
                metadata={"stage": "memory", "depends_on": [artifact_rows[2].row_id]},
            )
        )

        scorecard_text = self.extract_role_scorecard(role_name=role.name, role_block=revision, job_id=role.job_id)
        artifact_rows.append(
            self.workflow_repository.create_role_artifact_row(
                run_id=run_id,
                job_id=role.job_id,
                role_name=role.name,
                cache_key=cache_key,
                artifact_type="scorecard",
                content=scorecard_text,
                metadata={"stage": "scorecard", "depends_on": [artifact_rows[2].row_id]},
            )
        )

        scorecard = self.parse_scorecard(scorecard_text)
        confidence = self._extract_confidence(revision)
        return RoleEvaluationArtifacts(
            job_id=role.job_id,
            role_name=role.name,
            cache_key=cache_key,
            support_context_fingerprint=support_context_fingerprint,
            analysis=analysis,
            critique=critique,
            revision=revision,
            memory=memory,
            scorecard_text=scorecard_text,
            scorecard=scorecard,
            weighted_score=scorecard.weighted_score(),
            confidence=confidence,
            artifact_rows=artifact_rows,
            source="fresh",
        )

    def analyze_text(self, *, question: str, text: str, label: str, job_id: str) -> str:
        return self._ask(
            prompt=f"""Analyze this document.

Document: {label}

Question:
{question}

Full text:
{text}

Output format:
BLOCK
- Key points
- Assumptions/unknowns
- Confidence (0.0-1.0)
""",
            metadata={"stage": "analyze", "job_id": job_id},
        )

    def critique_analysis(self, *, question: str, analysis: str, label: str, job_id: str) -> str:
        return self._ask(
            prompt=f"""Critique this analysis for weaknesses, missing considerations, overconfidence, and unsupported assumptions.

Document: {label}

Question:
{question}

Analysis:
{analysis}

Output format:
CRITIQUE
- Weak points
- Missing considerations
- Overstated claims
- Confidence concerns
""",
            metadata={"stage": "critique", "job_id": job_id},
        )

    def revise_analysis(self, *, question: str, analysis: str, critique: str, label: str, job_id: str) -> str:
        return self._ask(
            prompt=f"""Revise the original analysis using the critique.

Document: {label}

Question:
{question}

Original analysis:
{analysis}

Critique:
{critique}

Output format:
BLOCK
- Fit summary
- Probability of interview (0-100%)
- Probability of advancing through interviews (0-100%)
- Probability of offer (0-100%)
- Long-term compensation trajectory
- Strategic career value
- Main strengths
- Main risks/gaps
- Apply timing recommendation
- Assumptions/unknowns
- Confidence (0.0-1.0)
""",
            metadata={"stage": "revise", "job_id": job_id},
        )

    def extract_role_memory(self, *, role_name: str, role_block: str, job_id: str) -> str:
        return self._ask(
            prompt=f"""Extract a structured memory buffer for this role analysis.

Role: {role_name}

Role analysis:
{role_block}

Output format:
MEMORY
- Best-fit themes
- Probability of interview (0-100%)
- Probability of advancing (0-100%)
- Probability of offer (0-100%)
- Main strengths
- Main risks/gaps
- Compensation/upside signal
- Apply timing recommendation
""",
            metadata={"stage": "memory", "job_id": job_id},
        )

    def extract_role_scorecard(self, *, role_name: str, role_block: str, job_id: str) -> str:
        return self._ask(
            prompt=f"""Extract a numeric scorecard from this role analysis.

Role: {role_name}

Role analysis:
{role_block}

Scoring rules:
- Interview Probability: 0-100
- Offer Probability If Interviewed: 0-100
- Long-Term Compensation Trajectory: 1-10
- Strategic Career Value: 1-10
- Fit With Background: 1-10
- Real Skill Mismatch Severity: 1-10
  (1 = almost no real mismatch, 10 = major real mismatch)

Output format:
SCORECARD
Interview Probability: <number>
Offer Probability If Interviewed: <number>
Long-Term Compensation Trajectory: <number>
Strategic Career Value: <number>
Fit With Background: <number>
Real Skill Mismatch Severity: <number>
""",
            metadata={"stage": "scorecard", "job_id": job_id},
        )

    def compare_two_roles(
        self,
        *,
        left: RoleEvaluationArtifacts,
        right: RoleEvaluationArtifacts,
    ) -> str:
        return self._ask(
            prompt=f"""Compare these two roles for this candidate.

Role A: {left.role_name}
Analysis A:
{left.revision}

Role B: {right.role_name}
Analysis B:
{right.revision}

Question:
Which role should be prioritized first, and why? Compare on probability of interview,
probability of offer, long-term upside, and strategic career value.

Output format:
COMPARISON
- Preferred role
- Why it wins
- What Role A does better
- What Role B does better
- Main uncertainty
""",
            metadata={
                "stage": "pairwise_compare",
                "left_job_id": left.job_id,
                "right_job_id": right.job_id,
                "left_artifact_row_ids": [row.row_id for row in left.artifact_rows],
                "right_artifact_row_ids": [row.row_id for row in right.artifact_rows],
            },
        )

    def _build_pairwise_comparisons(
        self,
        *,
        run_id: str,
        role_artifacts: Sequence[RoleEvaluationArtifacts],
    ) -> list[PairwiseComparison]:
        comparisons: list[PairwiseComparison] = []
        for index, left in enumerate(role_artifacts):
            for right in role_artifacts[index + 1 :]:
                comparison_text = self.compare_two_roles(left=left, right=right)
                comparison = PairwiseComparison(
                    left_job_id=left.job_id,
                    right_job_id=right.job_id,
                    left_role_name=left.role_name,
                    right_role_name=right.role_name,
                    left_artifact_row_ids=[row.row_id for row in left.artifact_rows],
                    right_artifact_row_ids=[row.row_id for row in right.artifact_rows],
                    comparison_text=comparison_text,
                )
                comparison.comparison_row_id = self.workflow_repository.save_pairwise_comparison(
                    run_id=run_id,
                    comparison=comparison,
                )
                comparisons.append(comparison)
        return comparisons

    def _synthesize_final_ranking(
        self,
        *,
        role_artifacts: Sequence[RoleEvaluationArtifacts],
        pairwise_comparisons: Sequence[PairwiseComparison],
    ) -> str:
        all_blocks = [f"ROLE ANALYSIS: {item.role_name}\n{item.revision}" for item in role_artifacts]
        all_blocks.extend(self._render_memory_score_block(item) for item in role_artifacts)
        all_blocks.extend(self._render_comparison_block(item) for item in pairwise_comparisons)

        return self.recursive_reduce(
            question=(
                "Using the support documents, full role analyses, memory buffers, and pairwise comparisons, "
                "determine the optimal order for this candidate to apply.\n\n"
                "Optimization criteria:\n"
                "1. Probability of receiving an interview\n"
                "2. Probability of receiving an offer if interviewed\n"
                "3. Long-term compensation trajectory\n"
                "4. Strategic career value\n"
                "5. Fit with candidate skills and interests\n\n"
                "Return ONLY the top 6 recommended jobs.\n"
                "For each role include:\n"
                "- Interview probability (0-100%)\n"
                "- Offer probability conditional on interview\n"
                "- Why it ranks at that position\n"
                "- Main strengths\n"
                "- Main risks\n"
                "- Whether to apply immediately or after preparation\n\n"
                "Then recommend a phased application order."
            ),
            blocks=all_blocks,
        )

    def recursive_reduce(
        self,
        *,
        question: str,
        blocks: Sequence[str],
        group_size: int | None = None,
        block_label: str = "BLOCK",
    ) -> str:
        effective_group_size = group_size or self.recursive_group_size
        if len(blocks) <= effective_group_size:
            joined = "\n\n".join(blocks)
            return self._ask(
                prompt=f"""Answer the question using these analysis blocks.

Question:
{question}

Blocks:
{joined}

Output:
- Final answer
- Top 3 caveats
- Confidence (0.0-1.0)
""",
                metadata={"stage": "recursive_reduce_final"},
            )

        reduced_blocks: list[str] = []
        for start in range(0, len(blocks), effective_group_size):
            joined = "\n\n".join(blocks[start : start + effective_group_size])
            merged = self._ask(
                prompt=f"""Merge these analysis blocks into one higher-level block.

Question:
{question}

Blocks:
{joined}

Output format:
{block_label}
- Key points
- Assumptions/unknowns
- Confidence (0.0-1.0)
""",
                metadata={"stage": "recursive_reduce_merge"},
            )
            reduced_blocks.append(merged)
        return self.recursive_reduce(
            question=question,
            blocks=reduced_blocks,
            group_size=effective_group_size,
            block_label=block_label,
        )

    def parse_scorecard(self, scorecard_text: str) -> RoleScorecard:
        return RoleScorecard(
            interview_probability=self._extract_number(scorecard_text, "Interview Probability"),
            offer_probability_if_interviewed=self._extract_number(scorecard_text, "Offer Probability If Interviewed"),
            long_term_compensation_trajectory=self._extract_number(scorecard_text, "Long-Term Compensation Trajectory"),
            strategic_career_value=self._extract_number(scorecard_text, "Strategic Career Value"),
            fit_with_background=self._extract_number(scorecard_text, "Fit With Background"),
            real_skill_mismatch_severity=self._extract_number(scorecard_text, "Real Skill Mismatch Severity"),
        )

    def _compose_role_context(self, *, role: RoleDocument, support_context: str) -> str:
        return f"""SUPPORT CONTEXT
{support_context}

JOB DESCRIPTION
### {role.name}
{role.content}
"""

    def _fit_evaluation_question(self) -> str:
        return (
            "Evaluate how strong a fit this role is for the candidate using the support documents.\n"
            "Explicitly assess:\n"
            "- Probability of getting an interview (0-100%)\n"
            "- Probability of receiving an offer if interviewed (0-100%)\n"
            "- Long-term compensation trajectory\n"
            "- Strategic career value\n"
            "- Fit with the candidate's background and interests\n"
            "- Major strengths in candidacy\n"
            "- Major risks or gaps\n"
            "Distinguish between:\n"
            "- Real skill mismatches\n"
            "- Missing signals caused by resume framing\n"
            "Then recommend whether to:\n"
            "- Apply immediately\n"
            "- Apply after tailoring resume\n"
            "- Apply after additional preparation"
        )

    def _ask(self, *, prompt: str, metadata: dict[str, Any] | None = None, max_tokens: int = 8096) -> str:
        return self.llm_client.complete(
            prompt=prompt,
            system=self.system_prompt,
            max_tokens=max_tokens,
            metadata=metadata,
        ).strip()

    def _render_memory_score_block(self, artifact: RoleEvaluationArtifacts) -> str:
        return (
            f"ROLE SCORECARD: {artifact.role_name}\n"
            f"{artifact.scorecard_text}\n"
            f"Weighted Score: {artifact.weighted_score:.4f}\n\n"
            f"{artifact.memory}"
        )

    def _render_comparison_block(self, comparison: PairwiseComparison) -> str:
        row_suffix = f"\nComparison Row ID: {comparison.comparison_row_id}" if comparison.comparison_row_id else ""
        return (
            f"COMPARISON: {comparison.left_role_name} vs {comparison.right_role_name}\n"
            f"Left Artifact Rows: {', '.join(comparison.left_artifact_row_ids)}\n"
            f"Right Artifact Rows: {', '.join(comparison.right_artifact_row_ids)}\n"
            f"{comparison.comparison_text}{row_suffix}"
        )

    @staticmethod
    def _cache_key(*, role_name: str, role_text: str, support_context: str) -> str:
        raw = f"{role_name}||{role_text}||{support_context}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    @staticmethod
    def _support_context_fingerprint(support_context: str) -> str:
        return hashlib.sha256(support_context.encode()).hexdigest()[:16]

    @staticmethod
    def _extract_number(text: str, label: str) -> float:
        match = re.search(rf"{re.escape(label)}:\s*([0-9]+(?:\.[0-9]+)?)", text)
        return float(match.group(1)) if match else 0.0

    @staticmethod
    def _extract_confidence(text: str) -> float:
        match = re.search(r"Confidence\s*\(?0\.0-?1\.0\)?\s*:\s*([0-9]+(?:\.[0-9]+)?)", text, flags=re.IGNORECASE)
        if not match:
            match = re.search(r"Confidence\s*[:\-]\s*([0-9]+(?:\.[0-9]+)?)", text, flags=re.IGNORECASE)
        return float(match.group(1)) if match else 0.0


class StubLLMCompletionClient:
    """
    Minimal placeholder to keep the module importable before live LLM wiring.
    """

    def complete(
        self,
        *,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 8096,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        raise NotImplementedError("TODO: wire a production LLM client that satisfies LLMCompletionClient")


class EchoLLMCompletionClient:
    """
    Tiny deterministic test double for local smoke tests.
    """

    def complete(
        self,
        *,
        prompt: str,
        system: str | None = None,
        max_tokens: int = 8096,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        stage = (metadata or {}).get("stage", "unknown")
        if stage == "scorecard":
            return (
                "SCORECARD\n"
                "Interview Probability: 72\n"
                "Offer Probability If Interviewed: 41\n"
                "Long-Term Compensation Trajectory: 8\n"
                "Strategic Career Value: 7\n"
                "Fit With Background: 7\n"
                "Real Skill Mismatch Severity: 3\n"
            )
        if stage in {"analyze", "critique", "revise", "memory", "pairwise_compare", "recursive_reduce_merge", "recursive_reduce_final"}:
            return f"{stage.upper()}\nConfidence: 0.71\n"
        return "BLOCK\nConfidence: 0.5\n"


class InMemoryContextRepository:
    def __init__(self, bundle: ContextBundle) -> None:
        self.bundle = bundle

    def load_context_bundle(self, *, run_id: str) -> ContextBundle:
        return self.bundle


class InMemoryWorkflowRepository:
    def __init__(self) -> None:
        self.artifact_bundles: dict[tuple[str, str], RoleEvaluationArtifacts] = {}
        self.artifact_rows: list[dict[str, Any]] = []
        self.pairwise: list[PairwiseComparison] = []
        self.final_rankings: list[FinalRankingResult] = []

    def get_cached_role_artifacts(self, *, cache_key: str, job_id: str) -> RoleEvaluationArtifacts | None:
        return self.artifact_bundles.get((cache_key, job_id))

    def create_role_artifact_row(
        self,
        *,
        run_id: str,
        job_id: str,
        role_name: str,
        cache_key: str,
        artifact_type: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> ArtifactRowReference:
        row_id = f"artifact-{len(self.artifact_rows) + 1}"
        self.artifact_rows.append(
            {
                "id": row_id,
                "run_id": run_id,
                "job_id": job_id,
                "role_name": role_name,
                "cache_key": cache_key,
                "artifact_type": artifact_type,
                "content": content,
                "metadata": metadata or {},
            }
        )
        return ArtifactRowReference(row_id=row_id, artifact_type=artifact_type)

    def upsert_role_artifact_bundle(self, *, run_id: str, artifact: RoleEvaluationArtifacts) -> None:
        self.artifact_bundles[(artifact.cache_key, artifact.job_id)] = artifact

    def save_pairwise_comparison(self, *, run_id: str, comparison: PairwiseComparison) -> str | None:
        comparison_id = f"comparison-{len(self.pairwise) + 1}"
        comparison.comparison_row_id = comparison_id
        self.pairwise.append(comparison)
        return comparison_id

    def save_final_ranking(self, *, run_id: str, result: FinalRankingResult) -> None:
        self.final_rankings.append(result)


class SupabaseClientFactory:
    """
    Optional runtime loader so this module remains importable without supabase-py installed.
    """

    @staticmethod
    def create(*, url: str, key: str) -> Any:
        try:
            from supabase import create_client  # type: ignore
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "supabase-py is not installed. Add 'supabase>=2' to project dependencies before using SupabaseClientFactory."
            ) from exc
        return create_client(url, key)


def _response_rows(response: Any) -> list[dict[str, Any]]:
    data = getattr(response, "data", None)
    if data is None:
        return []
    if isinstance(data, list):
        return [cast(dict[str, Any], item) for item in data]
    if isinstance(data, dict):
        return [cast(dict[str, Any], data)]
    return []


def _require_single_row(response: Any, table_name: str) -> dict[str, Any]:
    rows = _response_rows(response)
    if not rows:
        raise ValueError(f"Expected inserted row from table '{table_name}', but Supabase returned no data")
    return rows[0]


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if value is None:
        return {}
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def build_supabase_workflow(*, supabase_client: Any, llm_client: LLMCompletionClient) -> RLMSupabaseWorkflow:
    tables = SupabaseTableNames()
    return RLMSupabaseWorkflow(
        context_repository=SupabaseContextRepository(supabase_client, tables=tables),
        workflow_repository=SupabaseWorkflowRepository(supabase_client, tables=tables),
        llm_client=llm_client,
    )


def run_local_smoke_test() -> FinalRankingResult:
    bundle = ContextBundle(
        support_documents=[
            ContextDocument(document_id="resume", name="Resume", content="Python, analytics, product, hiring"),
            ContextDocument(document_id="notes", name="Notes", content="Prefers strategic IC and platform roles"),
        ],
        role_documents=[
            RoleDocument(job_id="job-1", name="Senior Data Product Manager", content="Own data platform roadmap and partner with engineering."),
            RoleDocument(job_id="job-2", name="Analytics Engineering Lead", content="Build analytics systems, mentor team, and improve decision support."),
        ],
    )
    workflow = RLMSupabaseWorkflow(
        context_repository=InMemoryContextRepository(bundle),
        workflow_repository=InMemoryWorkflowRepository(),
        llm_client=EchoLLMCompletionClient(),
    )
    return workflow.run_role_ranking(run_id=f"smoke-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}")
