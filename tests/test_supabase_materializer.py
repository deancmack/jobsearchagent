from job_search_agent.graph import PipelineRunner
from job_search_agent.config import Settings
from job_search_agent.rlm_adapter import StubRLMAdapter
from job_search_agent.schemas import (
    FetchMetadata,
    JobRuntimeState,
    NormalizedJob,
    RunManifest,
    SalaryInfo,
)
from job_search_agent.storage import StorageManager


class FakeTable:
    def __init__(self, sink: list[tuple[str, dict, str | None]]) -> None:
        self.sink = sink
        self.name = ""

    def upsert(self, payload, on_conflict=None):
        self.sink.append((self.name, payload, on_conflict))
        return self

    def execute(self):
        return type("Response", (), {"data": []})()


class FakeSupabaseClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict, str | None]] = []

    def table(self, name: str):
        table = FakeTable(self.calls)
        table.name = name
        return table


def test_materialize_supabase_inputs_writes_candidate_and_role_documents(tmp_path) -> None:
    from job_search_agent.supabase_materializer import SupabasePipelineMaterializer

    settings = Settings.from_project_root(tmp_path)
    storage = StorageManager(tmp_path)
    fake_client = FakeSupabaseClient()
    materializer = SupabasePipelineMaterializer(fake_client)
    runner = PipelineRunner(settings=settings, storage=storage, adapter=StubRLMAdapter(), materializer=materializer)

    normalized = NormalizedJob(
        job_id="job-1",
        run_id="run-1",
        source_url="https://example.com/job",
        final_url="https://example.com/job",
        fetched_at="2026-04-07T18:00:00Z",
        job_title="Senior Product Analyst",
        company="Acme",
        location="Remote",
        salary=SalaryInfo(present=True, currency="USD", period="year", min=100000, max=140000, raw_text="$100k-$140k"),
        role_summary="This is a sufficiently long role summary that passes minimum thresholds for the test case.",
        core_responsibilities=["One long responsibility", "Two long responsibility", "Three long responsibility"],
        required_qualifications=["Python and analytics", "Stakeholder communication"],
        validation_status="accepted",
        dedupe_fingerprint="abc123",
        raw_text_length=2400,
        extraction_confidence=0.91,
    )

    state = {
        "run_id": "run-1",
        "run_manifest": RunManifest(
            run_id="run-1",
            input_urls=["https://example.com/job"],
            accepted_job_ids=["job-1"],
            rejected_job_ids=[],
            started_at="2026-04-07T18:00:00Z",
        ),
        "job_states": {
            "job-1": JobRuntimeState(job_id="job-1", url="https://example.com/job", status="accepted")
        },
        "fetch_metadata": {
            "job-1": FetchMetadata(
                source_url="https://example.com/job",
                fetched_at="2026-04-07T18:00:00Z",
                final_url="https://example.com/job",
                fetch_success=True,
            )
        },
        "raw_html": {"job-1": "<html><body>job</body></html>"},
        "clean_text": {"job-1": "clean text"},
        "normalized_jobs": {"job-1": normalized},
        "normalized_txt": {"job-1": "normalized txt"},
        "analyses": {},
        "candidate_profile_bundle": "candidate profile text",
        "supabase_materialized_job_ids": [],
    }

    result = runner.materialize_supabase_inputs(state)

    assert result["supabase_materialized_job_ids"] == ["job-1"]
    table_names = [name for name, _, _ in fake_client.calls]
    assert "candidate_context_documents" in table_names
    assert "rlm_context_documents" in table_names
    assert "job_source_records" in table_names
    assert "job_clean_text" in table_names
    assert "job_normalized_documents" in table_names
    assert "rlm_role_documents" in table_names
