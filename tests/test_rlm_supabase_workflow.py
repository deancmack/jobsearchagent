from job_search_agent.rlm_supabase_workflow import run_local_smoke_test


def test_run_local_smoke_test_produces_ranked_result() -> None:
    result = run_local_smoke_test()

    assert result.final_synthesis
    assert len(result.role_artifacts) == 2
    assert len(result.pairwise_comparisons) == 1
    assert result.role_artifacts[0].job_id in {"job-1", "job-2"}
    assert result.role_artifacts[0].weighted_score >= result.role_artifacts[1].weighted_score
