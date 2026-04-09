from __future__ import annotations

from datetime import datetime, UTC
from pathlib import Path
from typing import TypedDict

from job_search_agent.config import Settings
from job_search_agent.ingestion import generate_run_id, load_urls_from_file, make_job_id
from job_search_agent.ranking import rank_jobs
from job_search_agent.renderer import render_normalized_txt
from job_search_agent.report_writer import write_markdown_report
from job_search_agent.rlm_adapter import RLMAdapter, load_candidate_profile_bundle
from job_search_agent.schemas import AnalysisResult, FetchMetadata, JobRuntimeState, NormalizedJob, RunManifest
from job_search_agent.storage import StorageManager
from job_search_agent.validation import validate_job


class PipelineState(TypedDict, total=False):
    input_file: str
    profile_dir: str
    run_id: str
    run_manifest: RunManifest
    job_states: dict[str, JobRuntimeState]
    fetch_metadata: dict[str, FetchMetadata]
    raw_html: dict[str, str]
    clean_text: dict[str, str]
    normalized_jobs: dict[str, NormalizedJob]
    normalized_txt: dict[str, str]
    analyses: dict[str, AnalysisResult]
    rankings: list[dict]
    report_path: str
    candidate_profile_bundle: str


class PipelineRunner:
    def __init__(self, settings: Settings, storage: StorageManager, adapter: RLMAdapter) -> None:
        self.settings = settings
        self.storage = storage
        self.adapter = adapter
        self.normalizer = None

    def ingest_links(self, state: PipelineState) -> PipelineState:
        input_file = Path(state["input_file"])
        urls = load_urls_from_file(input_file)
        run_id = generate_run_id()
        run_manifest = RunManifest(
            run_id=run_id,
            input_urls=urls,
            accepted_job_ids=[],
            rejected_job_ids=[],
            started_at=datetime.now(UTC),
        )
        job_states = {
            make_job_id(run_id, url): JobRuntimeState(job_id=make_job_id(run_id, url), url=url, status="ingested")
            for url in urls
        }
        candidate_profile_bundle = load_candidate_profile_bundle(Path(state["profile_dir"]))
        return {
            "run_id": run_id,
            "run_manifest": run_manifest,
            "job_states": job_states,
            "fetch_metadata": {},
            "raw_html": {},
            "clean_text": {},
            "normalized_jobs": {},
            "normalized_txt": {},
            "analyses": {},
            "candidate_profile_bundle": candidate_profile_bundle,
        }

    def fetch_job_page(self, state: PipelineState) -> PipelineState:
        fetch_metadata = dict(state["fetch_metadata"])
        raw_html = dict(state["raw_html"])
        job_states = dict(state["job_states"])
        from job_search_agent.fetcher import fetch_job_page

        for job_id, runtime in job_states.items():
            html, metadata = fetch_job_page(runtime.url, self.settings.request_timeout_seconds)
            fetch_metadata[job_id] = metadata
            raw_html[job_id] = html
            raw_path = self.storage.write_text("raw_html", f"{state['run_id']}_{job_id}.html", html)
            runtime.raw_path = str(raw_path)
            runtime.status = "fetched" if metadata.fetch_success else "failed"
            if not metadata.fetch_success and metadata.fetch_error:
                runtime.errors.append(metadata.fetch_error)
        return {"fetch_metadata": fetch_metadata, "raw_html": raw_html, "job_states": job_states}

    def extract_clean_text(self, state: PipelineState) -> PipelineState:
        clean_text_by_job = dict(state["clean_text"])
        job_states = dict(state["job_states"])
        from job_search_agent.extractor import extract_clean_text

        for job_id, runtime in job_states.items():
            if runtime.status == "failed":
                continue
            clean_text = extract_clean_text(state["raw_html"][job_id])
            clean_text_by_job[job_id] = clean_text
            clean_path = self.storage.write_text("clean_text", f"{state['run_id']}_{job_id}.txt", clean_text)
            runtime.clean_text_path = str(clean_path)
            runtime.status = "extracted"
        return {"clean_text": clean_text_by_job, "job_states": job_states}

    def normalize_job_description(self, state: PipelineState) -> PipelineState:
        if self.normalizer is None:
            from job_search_agent.normalization import JobNormalizer

            self.normalizer = JobNormalizer()
        jobs = dict(state["normalized_jobs"])
        job_states = dict(state["job_states"])
        for job_id, runtime in job_states.items():
            fetch_metadata = state["fetch_metadata"].get(job_id)
            if runtime.status == "failed":
                normalized = NormalizedJob(
                    job_id=job_id,
                    run_id=state["run_id"],
                    source_url=runtime.url,
                    final_url=fetch_metadata.final_url if fetch_metadata else runtime.url,
                    fetched_at=fetch_metadata.fetched_at if fetch_metadata else state["run_manifest"].started_at,
                    parse_warnings=["Fetch failed before extraction"],
                    missing_fields=[
                        "job_title",
                        "company",
                        "location",
                        "work_mode",
                        "salary",
                        "role_summary",
                        "core_responsibilities",
                        "required_qualifications",
                    ],
                    rejection_reasons=["fetch failed"],
                    dedupe_fingerprint=job_id,
                    raw_text_length=0,
                )
                jobs[job_id] = normalized
                runtime.status = "normalized"
                continue
            if runtime.status != "extracted":
                continue
            normalized = self.normalizer.normalize(
                job_id=job_id,
                run_id=state["run_id"],
                source_url=runtime.url,
                final_url=fetch_metadata.final_url if fetch_metadata else runtime.url,
                fetched_at=fetch_metadata.fetched_at if fetch_metadata else state["run_manifest"].started_at,
                raw_html=state["raw_html"].get(job_id, ""),
                clean_text=state["clean_text"].get(job_id, ""),
            )
            jobs[job_id] = normalized
            runtime.status = "normalized"
        return {"normalized_jobs": jobs, "job_states": job_states}

    def validate_job(self, state: PipelineState) -> PipelineState:
        jobs = dict(state["normalized_jobs"])
        job_states = dict(state["job_states"])
        manifest = state["run_manifest"]
        for job_id, job in jobs.items():
            validated = validate_job(job, self.settings)
            jobs[job_id] = validated
            json_path = self.storage.write_json("normalized_json", f"{state['run_id']}_{job_id}.json", validated)
            runtime = job_states[job_id]
            runtime.normalized_json_path = str(json_path)
            if validated.validation_status == "accepted":
                runtime.status = "accepted"
                manifest.accepted_job_ids.append(job_id)
            else:
                runtime.status = "rejected"
                runtime.rejection_reasons = list(validated.rejection_reasons)
                manifest.rejected_job_ids.append(job_id)
        return {"normalized_jobs": jobs, "job_states": job_states, "run_manifest": manifest}

    def reject_job(self, state: PipelineState) -> PipelineState:
        return {}

    def render_normalized_txt(self, state: PipelineState) -> PipelineState:
        txt_payloads = dict(state["normalized_txt"])
        job_states = dict(state["job_states"])
        for job_id in state["run_manifest"].accepted_job_ids:
            job = state["normalized_jobs"][job_id]
            rendered = render_normalized_txt(job)
            txt_payloads[job_id] = rendered
            txt_path = self.storage.write_text("normalized_txt", f"{state['run_id']}_{job_id}.txt", rendered)
            job_states[job_id].normalized_txt_path = str(txt_path)
        return {"normalized_txt": txt_payloads, "job_states": job_states}

    def run_rlm_fit_analysis(self, state: PipelineState) -> PipelineState:
        analyses = dict(state["analyses"])
        for job_id in state["run_manifest"].accepted_job_ids:
            rendered = state["normalized_txt"][job_id]
            analyses[job_id] = self.adapter.analyze(
                job_id=job_id,
                normalized_job_txt=rendered,
                candidate_profile_bundle=state["candidate_profile_bundle"],
            )
        return {"analyses": analyses}

    def store_analysis(self, state: PipelineState) -> PipelineState:
        job_states = dict(state["job_states"])
        for job_id, analysis in state["analyses"].items():
            analysis_path = self.storage.write_json("analysis", f"{state['run_id']}_{job_id}.json", analysis)
            job_states[job_id].analysis_path = str(analysis_path)
            job_states[job_id].status = "analyzed"
        return {"job_states": job_states}

    def aggregate_results(self, state: PipelineState) -> PipelineState:
        rankings = [item.model_dump(mode="json") for item in rank_jobs(state["analyses"])]
        return {"rankings": rankings}

    def generate_daily_report(self, state: PipelineState) -> PipelineState:
        ranked_models = rank_jobs(state["analyses"])
        report = write_markdown_report(
            manifest=state["run_manifest"],
            jobs=state["normalized_jobs"],
            analyses=state["analyses"],
            rankings=ranked_models,
        )
        report_path = self.storage.write_text("reports", f"{state['run_id']}.md", report)
        manifest = state["run_manifest"]
        manifest.report_paths.append(str(report_path))
        manifest.completed_at = datetime.now(UTC)
        self.storage.write_json("manifests", f"{state['run_id']}.json", manifest)
        state_path_payload = {
            "run_id": state["run_id"],
            "job_states": {job_id: runtime.model_dump(mode="json") for job_id, runtime in state["job_states"].items()},
        }
        self.storage.write_json("state", f"{state['run_id']}.json", state_path_payload)
        return {"report_path": str(report_path), "run_manifest": manifest}

    def route_after_validation(self, state: PipelineState) -> str:
        if state["run_manifest"].rejected_job_ids:
            return "reject_job"
        if state["run_manifest"].accepted_job_ids:
            return "render_normalized_txt"
        return "aggregate_results"

    def route_after_reject(self, state: PipelineState) -> str:
        if state["run_manifest"].accepted_job_ids:
            return "render_normalized_txt"
        return "aggregate_results"


def build_graph(runner: PipelineRunner):
    from langgraph.graph import END, START, StateGraph

    graph = StateGraph(PipelineState)
    graph.add_node("ingest_links", runner.ingest_links)
    graph.add_node("fetch_job_page", runner.fetch_job_page)
    graph.add_node("extract_clean_text", runner.extract_clean_text)
    graph.add_node("normalize_job_description", runner.normalize_job_description)
    graph.add_node("validate_job", runner.validate_job)
    graph.add_node("reject_job", runner.reject_job)
    graph.add_node("render_normalized_txt", runner.render_normalized_txt)
    graph.add_node("run_rlm_fit_analysis", runner.run_rlm_fit_analysis)
    graph.add_node("store_analysis", runner.store_analysis)
    graph.add_node("aggregate_results", runner.aggregate_results)
    graph.add_node("generate_daily_report", runner.generate_daily_report)

    graph.add_edge(START, "ingest_links")
    graph.add_edge("ingest_links", "fetch_job_page")
    graph.add_edge("fetch_job_page", "extract_clean_text")
    graph.add_edge("extract_clean_text", "normalize_job_description")
    graph.add_edge("normalize_job_description", "validate_job")
    graph.add_conditional_edges(
        "validate_job",
        runner.route_after_validation,
        {
            "reject_job": "reject_job",
            "render_normalized_txt": "render_normalized_txt",
            "aggregate_results": "aggregate_results",
        },
    )
    graph.add_conditional_edges(
        "reject_job",
        runner.route_after_reject,
        {
            "render_normalized_txt": "render_normalized_txt",
            "aggregate_results": "aggregate_results",
        },
    )
    graph.add_edge("render_normalized_txt", "run_rlm_fit_analysis")
    graph.add_edge("run_rlm_fit_analysis", "store_analysis")
    graph.add_edge("store_analysis", "aggregate_results")
    graph.add_edge("aggregate_results", "generate_daily_report")
    graph.add_edge("generate_daily_report", END)
    return graph.compile()
