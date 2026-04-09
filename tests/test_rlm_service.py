from pathlib import Path

from job_search_agent.config import Settings
from job_search_agent.graph import PipelineRunner
from job_search_agent.rlm_adapter import StubRLMAdapter
from job_search_agent.rlm_service import RLMPipelineService
from job_search_agent.storage import StorageManager
from job_search_agent.supabase_materializer import NullPipelineMaterializer


class FakeWorkflowArtifact:
    def __init__(self, job_id: str, weighted_score: float = 0.77) -> None:
        from job_search_agent.rlm_supabase_workflow import RoleScorecard

        self.job_id = job_id
        self.role_name = f"Role for {job_id}"
        self.revision = "- Fit summary\n- Apply timing recommendation"
        self.memory = "- Best-fit themes\n- Main strengths"
        self.critique = "- Weak points\n- Confidence concerns"
        self.confidence = 0.82
        self.scorecard = RoleScorecard(
            interview_probability=78,
            offer_probability_if_interviewed=44,
            long_term_compensation_trajectory=8,
            strategic_career_value=7,
            fit_with_background=7,
            real_skill_mismatch_severity=2,
        )
        self.weighted_score = weighted_score


class FakeWorkflowResult:
    def __init__(self) -> None:
        self.final_synthesis = "Top jobs ranked from DB-backed workflow"
        self.role_artifacts = [FakeWorkflowArtifact("job-1"), FakeWorkflowArtifact("job-2", weighted_score=0.73)]
        self.pairwise_comparisons = [object()]


class FakeRLMService(RLMPipelineService):
    def __init__(self, *, use_supabase_workflow: bool = True) -> None:
        super().__init__(adapter=StubRLMAdapter(), use_supabase_workflow=use_supabase_workflow, supabase_client=object())

    def run_db_backed_ranking(self, *, run_id: str):
        return FakeWorkflowResult()


def test_pipeline_runner_uses_db_backed_rlm_service_when_enabled(tmp_path: Path) -> None:
    settings = Settings.from_project_root(tmp_path)
    storage = StorageManager(tmp_path)
    runner = PipelineRunner(
        settings=settings,
        storage=storage,
        adapter=StubRLMAdapter(),
        materializer=NullPipelineMaterializer(),
        rlm_service=FakeRLMService(),
    )

    state = {
        "run_id": "run-1",
        "run_manifest": type("Manifest", (), {"accepted_job_ids": ["job-1", "job-2"]})(),
        "normalized_txt": {"job-1": "txt1", "job-2": "txt2"},
        "candidate_profile_bundle": "profile",
    }

    result = runner.run_rlm_fit_analysis(state)

    assert "analyses" in result
    assert "rlm_final_synthesis" in result
    assert result["analyses"]["job-1"].job_id == "job-1"
    assert result["analyses"]["job-1"].confidence == 0.82
