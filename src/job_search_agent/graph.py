from __future__ import annotations

import json
from datetime import datetime, UTC
from pathlib import Path
from typing import TypedDict

from job_search_agent.config import Settings
from job_search_agent.ingestion import (
    PastedJobInput,
    generate_continuation_run_id,
    generate_run_id,
    load_pasted_jobs_from_dir,
    load_urls_from_file,
    make_job_id,
    parse_pasted_job_blob,
)
from job_search_agent.ranking import rank_jobs
from job_search_agent.renderer import render_normalized_txt
from job_search_agent.report_writer import write_markdown_report
from job_search_agent.rlm_adapter import RLMAdapter, load_candidate_profile_bundle
from job_search_agent.rlm_service import RLMPipelineService
from job_search_agent.schemas import (
    AnalysisResult,
    FetchMetadata,
    JobRuntimeState,
    NormalizedJob,
    RLMReportBundle,
    RunManifest,
)
from job_search_agent.storage import StorageManager
from job_search_agent.supabase_materializer import NullPipelineMaterializer
from job_search_agent.validation import validate_job


class PipelineState(TypedDict, total=False):
    input_file: str
    pasted_dir: str
    profile_dir: str
    continue_run: str
    pasted_file: str
    run_id: str
    run_manifest: RunManifest
    job_states: dict[str, JobRuntimeState]
    pasted_inputs: dict[str, PastedJobInput]
    fetch_metadata: dict[str, FetchMetadata]
    raw_html: dict[str, str]
    clean_text: dict[str, str]
    normalized_jobs: dict[str, NormalizedJob]
    normalized_txt: dict[str, str]
    analyses: dict[str, AnalysisResult]
    rankings: list[dict]
    report_path: str
    candidate_profile_bundle: str
    supabase_materialized_job_ids: list[str]
    rlm_cache_status: dict[str, str]
    rlm_uncached_job_ids: list[str]
    rlm_pairwise_selected_job_ids: list[str]
    rlm_final_synthesis: str
    rlm_report_bundle: dict


class PipelineRunner:
    def __init__(
        self,
        settings: Settings,
        storage: StorageManager,
        adapter: RLMAdapter,
        materializer: object | None = None,
        rlm_service: RLMPipelineService | None = None,
    ) -> None:
        self.settings = settings
        self.storage = storage
        self.adapter = adapter
        self.materializer = materializer or NullPipelineMaterializer()
        self.rlm_service = rlm_service or RLMPipelineService(adapter=adapter)
        self.normalizer = None

    def ingest_inputs(self, state: PipelineState) -> PipelineState:
        continue_run = state.get("continue_run")
        if continue_run:
            return self._ingest_continuation_inputs(state, continue_run)

        run_id = generate_run_id()
        started_at = datetime.now(UTC)
        candidate_profile_bundle = load_candidate_profile_bundle(Path(state["profile_dir"]))
        print(f"[ingest] run_id={run_id}")

        input_urls: list[str] = []
        job_states: dict[str, JobRuntimeState] = {}
        fetch_metadata: dict[str, FetchMetadata] = {}
        clean_text: dict[str, str] = {}
        pasted_inputs: dict[str, PastedJobInput] = {}

        input_file = state.get("input_file")
        pasted_dir = state.get("pasted_dir")

        if input_file:
            urls = load_urls_from_file(Path(input_file))
            input_urls.extend(urls)
            print(f"[ingest] loaded {len(urls)} URL(s) from {input_file}")
            for url in urls:
                job_id = make_job_id(run_id, url)
                job_states[job_id] = JobRuntimeState(job_id=job_id, url=url, status="ingested", input_kind="url")

        if pasted_dir:
            self._append_pasted_dir_jobs(
                run_id=run_id,
                started_at=started_at,
                pasted_dir=Path(pasted_dir),
                input_urls=input_urls,
                job_states=job_states,
                fetch_metadata=fetch_metadata,
                clean_text=clean_text,
                pasted_inputs=pasted_inputs,
            )
            print(f"[ingest] loaded pasted jobs from {pasted_dir}")

        run_manifest = RunManifest(
            run_id=run_id,
            input_urls=input_urls,
            accepted_job_ids=[],
            rejected_job_ids=[],
            started_at=started_at,
        )
        return {
            "run_id": run_id,
            "run_manifest": run_manifest,
            "job_states": job_states,
            "pasted_inputs": pasted_inputs,
            "fetch_metadata": fetch_metadata,
            "raw_html": {},
            "clean_text": clean_text,
            "normalized_jobs": {},
            "normalized_txt": {},
            "analyses": {},
            "candidate_profile_bundle": candidate_profile_bundle,
            "supabase_materialized_job_ids": [],
            "rlm_cache_status": {},
            "rlm_uncached_job_ids": [],
            "rlm_pairwise_selected_job_ids": [],
            "rlm_final_synthesis": "",
            "rlm_report_bundle": {},
        }

    def _ingest_continuation_inputs(self, state: PipelineState, previous_run_id: str) -> PipelineState:
        prior_manifest, prior_state = self._load_prior_run(previous_run_id)
        run_id = generate_continuation_run_id(previous_run_id)
        started_at = datetime.now(UTC)
        candidate_profile_bundle = load_candidate_profile_bundle(Path(state["profile_dir"]))
        print(f"[ingest] continuation run_id={run_id} from {previous_run_id}")

        input_urls = list(prior_manifest.input_urls)
        job_states: dict[str, JobRuntimeState] = {}
        fetch_metadata: dict[str, FetchMetadata] = {}
        clean_text: dict[str, str] = {}
        pasted_inputs: dict[str, PastedJobInput] = {}
        normalized_jobs: dict[str, NormalizedJob] = {}
        analyses: dict[str, AnalysisResult] = {}

        accepted_job_ids: list[str] = []
        for job_id in prior_manifest.accepted_job_ids:
            runtime_payload = prior_state["job_states"].get(job_id)
            if not runtime_payload:
                continue
            runtime = JobRuntimeState(**runtime_payload)
            normalized_path = runtime.normalized_json_path
            if not normalized_path:
                continue
            normalized = NormalizedJob(**json.loads(Path(normalized_path).read_text(encoding="utf-8")))
            normalized_jobs[job_id] = normalized
            runtime.status = "accepted"
            runtime.analysis_path = None
            job_states[job_id] = runtime
            accepted_job_ids.append(job_id)
            if runtime.clean_text_path and Path(runtime.clean_text_path).exists():
                clean_text[job_id] = Path(runtime.clean_text_path).read_text(encoding="utf-8")
            analysis_path = runtime_payload.get("analysis_path")
            if analysis_path and Path(analysis_path).exists():
                analyses[job_id] = AnalysisResult(**json.loads(Path(analysis_path).read_text(encoding="utf-8")))

        pasted_file = state.get("pasted_file")
        if pasted_file:
            self._append_pasted_blob_jobs(
                run_id=run_id,
                started_at=started_at,
                pasted_file=Path(pasted_file),
                input_urls=input_urls,
                job_states=job_states,
                fetch_metadata=fetch_metadata,
                clean_text=clean_text,
                pasted_inputs=pasted_inputs,
            )

        run_manifest = RunManifest(
            run_id=run_id,
            input_urls=input_urls,
            accepted_job_ids=accepted_job_ids,
            rejected_job_ids=[],
            started_at=started_at,
        )
        return {
            "run_id": run_id,
            "run_manifest": run_manifest,
            "job_states": job_states,
            "pasted_inputs": pasted_inputs,
            "fetch_metadata": fetch_metadata,
            "raw_html": {},
            "clean_text": clean_text,
            "normalized_jobs": normalized_jobs,
            "normalized_txt": {},
            "analyses": analyses,
            "candidate_profile_bundle": candidate_profile_bundle,
            "supabase_materialized_job_ids": [],
            "rlm_cache_status": {},
            "rlm_uncached_job_ids": [],
            "rlm_pairwise_selected_job_ids": [],
            "rlm_final_synthesis": "",
            "rlm_report_bundle": {},
        }

    def _load_prior_run(self, run_id: str) -> tuple[RunManifest, dict]:
        manifest_path = self.storage.paths["manifests"] / f"{run_id}.json"
        state_path = self.storage.paths["state"] / f"{run_id}.json"
        if not manifest_path.exists():
            raise FileNotFoundError(f"Previous run manifest not found: {manifest_path}")
        if not state_path.exists():
            raise FileNotFoundError(f"Previous run state not found: {state_path}")
        manifest = RunManifest(**json.loads(manifest_path.read_text(encoding="utf-8")))
        prior_state = json.loads(state_path.read_text(encoding="utf-8"))
        return manifest, prior_state

    def _append_pasted_dir_jobs(
        self,
        *,
        run_id: str,
        started_at: datetime,
        pasted_dir: Path,
        input_urls: list[str],
        job_states: dict[str, JobRuntimeState],
        fetch_metadata: dict[str, FetchMetadata],
        clean_text: dict[str, str],
        pasted_inputs: dict[str, PastedJobInput],
    ) -> None:
        pasted_jobs = load_pasted_jobs_from_dir(pasted_dir)
        for pasted in pasted_jobs:
            self._register_pasted_job(
                run_id=run_id,
                started_at=started_at,
                pasted=pasted,
                input_urls=input_urls,
                job_states=job_states,
                fetch_metadata=fetch_metadata,
                clean_text=clean_text,
                pasted_inputs=pasted_inputs,
            )

    def _append_pasted_blob_jobs(
        self,
        *,
        run_id: str,
        started_at: datetime,
        pasted_file: Path,
        input_urls: list[str],
        job_states: dict[str, JobRuntimeState],
        fetch_metadata: dict[str, FetchMetadata],
        clean_text: dict[str, str],
        pasted_inputs: dict[str, PastedJobInput],
    ) -> None:
        if not pasted_file.exists():
            raise FileNotFoundError(f"Pasted blob file not found: {pasted_file}")

        stored_dir = self.storage.paths["inputs"] / "continuations" / run_id
        stored_dir.mkdir(parents=True, exist_ok=True)
        for index, (source_url, content) in enumerate(parse_pasted_job_blob(pasted_file), start=1):
            stored_path = stored_dir / f"pasted_job_{index:03d}.txt"
            header = f"Source URL: {source_url}\n\n" if source_url else ""
            stored_path.write_text(f"{header}{content.strip()}\n", encoding="utf-8")
            pasted = PastedJobInput(path=stored_path, content=content.strip(), source_url=source_url)
            self._register_pasted_job(
                run_id=run_id,
                started_at=started_at,
                pasted=pasted,
                input_urls=input_urls,
                job_states=job_states,
                fetch_metadata=fetch_metadata,
                clean_text=clean_text,
                pasted_inputs=pasted_inputs,
            )

    def _register_pasted_job(
        self,
        *,
        run_id: str,
        started_at: datetime,
        pasted: PastedJobInput,
        input_urls: list[str],
        job_states: dict[str, JobRuntimeState],
        fetch_metadata: dict[str, FetchMetadata],
        clean_text: dict[str, str],
        pasted_inputs: dict[str, PastedJobInput],
    ) -> None:
        source_ref = pasted.source_url or f"pasted:{pasted.path.name}"
        job_id = make_job_id(run_id, f"{pasted.path.resolve()}::{source_ref}")
        input_urls.append(source_ref)
        pasted_inputs[job_id] = pasted
        clean_text[job_id] = pasted.content
        clean_path = self.storage.write_text("clean_text", f"{run_id}_{job_id}.txt", pasted.content)
        fetch_metadata[job_id] = FetchMetadata(
            source_url=source_ref,
            fetched_at=started_at,
            final_url=pasted.source_url,
            fetch_success=True,
            fetch_method="pasted_text_file",
        )
        job_states[job_id] = JobRuntimeState(
            job_id=job_id,
            url=source_ref,
            status="extracted",
            input_kind="pasted",
            source_path=str(pasted.path.resolve()),
            clean_text_path=str(clean_path),
        )

    def fetch_job_page(self, state: PipelineState) -> PipelineState:
        fetch_metadata = dict(state["fetch_metadata"])
        raw_html = dict(state["raw_html"])
        job_states = dict(state["job_states"])
        from job_search_agent.fetcher import fetch_job_page

        for job_id, runtime in job_states.items():
            if runtime.input_kind == "pasted" or runtime.status != "ingested":
                continue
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
            if runtime.input_kind == "pasted" or runtime.status in {"failed", "extracted", "accepted", "analyzed"}:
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
            if runtime.status in {"accepted", "analyzed", "rejected"} and job_id in jobs:
                continue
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
            source_type = "pasted_job_description" if runtime.input_kind == "pasted" else "job_posting_page"
            normalized = self.normalizer.normalize(
                job_id=job_id,
                run_id=state["run_id"],
                source_url=runtime.url,
                final_url=fetch_metadata.final_url if fetch_metadata else runtime.url,
                fetched_at=fetch_metadata.fetched_at if fetch_metadata else state["run_manifest"].started_at,
                raw_html=state["raw_html"].get(job_id, ""),
                clean_text=state["clean_text"].get(job_id, ""),
            )
            normalized.source_type = source_type
            jobs[job_id] = normalized
            runtime.status = "normalized"
        return {"normalized_jobs": jobs, "job_states": job_states}

    def validate_job(self, state: PipelineState) -> PipelineState:
        jobs = dict(state["normalized_jobs"])
        job_states = dict(state["job_states"])
        manifest = state["run_manifest"]
        for job_id, job in jobs.items():
            runtime = job_states[job_id]
            if runtime.status != "normalized":
                continue
            validated = validate_job(job, self.settings)
            jobs[job_id] = validated
            json_path = self.storage.write_json("normalized_json", f"{state['run_id']}_{job_id}.json", validated)
            runtime.normalized_json_path = str(json_path)
            if validated.validation_status == "accepted":
                runtime.status = "accepted"
                manifest.accepted_job_ids.append(job_id)
            else:
                runtime.status = "rejected"
                runtime.rejection_reasons = list(validated.rejection_reasons)
                manifest.rejected_job_ids.append(job_id)
        print(f"[validate] accepted={len(manifest.accepted_job_ids)} rejected={len(manifest.rejected_job_ids)}")
        return {"normalized_jobs": jobs, "job_states": job_states, "run_manifest": manifest}

    def reject_job(self, state: PipelineState) -> PipelineState:
        return {}

    def render_normalized_txt(self, state: PipelineState) -> PipelineState:
        txt_payloads = dict(state["normalized_txt"])
        job_states = dict(state["job_states"])
        for job_id in state["run_manifest"].accepted_job_ids:
            if job_id in txt_payloads:
                continue
            job = state["normalized_jobs"][job_id]
            rendered = render_normalized_txt(job)
            txt_payloads[job_id] = rendered
            txt_path = self.storage.write_text("normalized_txt", f"{state['run_id']}_{job_id}.txt", rendered)
            job_states[job_id].normalized_txt_path = str(txt_path)
        print(f"[render] rendered {len(txt_payloads)} normalized TXT payload(s)")
        return {"normalized_txt": txt_payloads, "job_states": job_states}

    def materialize_supabase_inputs(self, state: PipelineState) -> PipelineState:
        materialized_job_ids = list(state.get("supabase_materialized_job_ids", []))
        already_materialized = set(materialized_job_ids)

        self.materializer.materialize_candidate_context(
            run_id=state["run_id"],
            candidate_profile_bundle=state["candidate_profile_bundle"],
        )

        for job_id in state["run_manifest"].accepted_job_ids:
            if job_id in already_materialized:
                continue
            runtime = state["job_states"][job_id]
            normalized_job = state["normalized_jobs"][job_id]
            normalized_txt = state["normalized_txt"][job_id]
            self.materializer.materialize_job_inputs(
                run_id=state["run_id"],
                job_id=job_id,
                runtime=runtime,
                fetch_metadata=state["fetch_metadata"].get(job_id),
                raw_html=state["raw_html"].get(job_id, ""),
                clean_text=state["clean_text"].get(job_id, ""),
                normalized_job=normalized_job,
                normalized_txt=normalized_txt,
            )
            materialized_job_ids.append(job_id)
        print(f"[supabase] materialized {len(materialized_job_ids)} accepted job(s)")
        return {"supabase_materialized_job_ids": materialized_job_ids}

    def check_rlm_cache(self, state: PipelineState) -> PipelineState:
        cache_status = self.rlm_service.probe_cache_status(
            run_id=state["run_id"],
            normalized_txt=state["normalized_txt"],
            accepted_job_ids=list(state["run_manifest"].accepted_job_ids),
            candidate_profile_bundle=state["candidate_profile_bundle"],
        )
        uncached_job_ids = [job_id for job_id, value in cache_status.items() if value != "cached"]
        print(f"[rlm-cache] status={cache_status}")
        return {
            "rlm_cache_status": cache_status,
            "rlm_uncached_job_ids": uncached_job_ids,
        }

    def select_pairwise_candidates(self, state: PipelineState) -> PipelineState:
        candidate_ids = state.get("rlm_uncached_job_ids") or list(state["run_manifest"].accepted_job_ids)
        if len(candidate_ids) <= 6:
            selected = list(candidate_ids)
        else:
            selected = list(candidate_ids[:6])
        print(f"[rlm-pairwise] selected_job_ids={selected}")
        return {"rlm_pairwise_selected_job_ids": selected}

    def run_rlm_fit_analysis(self, state: PipelineState) -> PipelineState:
        if self.rlm_service.should_use_supabase_workflow():
            uncached_job_ids = list(state.get("rlm_uncached_job_ids", []))
            target_job_ids = uncached_job_ids if uncached_job_ids else None
            print(f"[rlm] db-backed workflow active; target_job_ids={target_job_ids}")
            ranking_result = self.rlm_service.run_db_backed_ranking(
                run_id=state["run_id"],
                target_job_ids=target_job_ids,
            )
            analyses = self.rlm_service.build_analysis_results_from_final_ranking(ranking_result)
            report_bundle = self.rlm_service.build_rlm_report_bundle(ranking_result)
            print(f"[rlm] db-backed workflow returned {len(analyses)} analysis result(s)")
            return {
                "analyses": analyses,
                "rlm_final_synthesis": ranking_result.final_synthesis,
                "rlm_report_bundle": report_bundle.model_dump(mode="json"),
            }

        print("[rlm] legacy per-job adapter path active")
        analyses = self.rlm_service.run_legacy_per_job_analysis(
            accepted_job_ids=list(state["run_manifest"].accepted_job_ids),
            normalized_txt=state["normalized_txt"],
            candidate_profile_bundle=state["candidate_profile_bundle"],
        )
        return {"analyses": analyses, "rlm_report_bundle": {}}

    def store_analysis(self, state: PipelineState) -> PipelineState:
        job_states = dict(state["job_states"])
        for job_id, analysis in state["analyses"].items():
            analysis_path = self.storage.write_json("analysis", f"{state['run_id']}_{job_id}.json", analysis)
            if job_id in job_states:
                job_states[job_id].analysis_path = str(analysis_path)
                job_states[job_id].status = "analyzed"
        print(f"[analysis] stored {len(state['analyses'])} analysis file(s)")
        return {"job_states": job_states}

    def aggregate_results(self, state: PipelineState) -> PipelineState:
        rankings = [item.model_dump(mode="json") for item in rank_jobs(state["analyses"])]
        print(f"[aggregate] generated {len(rankings)} ranking row(s)")
        return {"rankings": rankings}

    def generate_daily_report(self, state: PipelineState) -> PipelineState:
        ranked_models = rank_jobs(state["analyses"])
        rlm_report_bundle_payload = state.get("rlm_report_bundle") or {}
        rlm_report_bundle = RLMReportBundle.model_validate(rlm_report_bundle_payload) if rlm_report_bundle_payload else None
        report = write_markdown_report(
            manifest=state["run_manifest"],
            jobs=state["normalized_jobs"],
            analyses=state["analyses"],
            rankings=ranked_models,
            rlm_report_bundle=rlm_report_bundle,
        )
        report_path = self.storage.write_text("reports", f"{state['run_id']}.md", report)
        manifest = state["run_manifest"]
        manifest.report_paths.append(str(report_path))
        manifest.completed_at = datetime.now(UTC)
        self.storage.write_json("manifests", f"{state['run_id']}.json", manifest)
        state_path_payload = {
            "run_id": state["run_id"],
            "job_states": {job_id: runtime.model_dump(mode="json") for job_id, runtime in state["job_states"].items()},
            "rlm_cache_status": state.get("rlm_cache_status", {}),
            "rlm_uncached_job_ids": state.get("rlm_uncached_job_ids", []),
            "rlm_pairwise_selected_job_ids": state.get("rlm_pairwise_selected_job_ids", []),
            "rlm_final_synthesis": state.get("rlm_final_synthesis", ""),
            "rlm_report_bundle": rlm_report_bundle_payload,
            "supabase_materialized_job_ids": state.get("supabase_materialized_job_ids", []),
        }
        self.storage.write_json("state", f"{state['run_id']}.json", state_path_payload)
        print(f"[report] wrote report to {report_path}")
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
    graph.add_node("ingest_inputs", runner.ingest_inputs)
    graph.add_node("fetch_job_page", runner.fetch_job_page)
    graph.add_node("extract_clean_text", runner.extract_clean_text)
    graph.add_node("normalize_job_description", runner.normalize_job_description)
    graph.add_node("validate_job", runner.validate_job)
    graph.add_node("reject_job", runner.reject_job)
    graph.add_node("render_normalized_txt", runner.render_normalized_txt)
    graph.add_node("materialize_supabase_inputs", runner.materialize_supabase_inputs)
    graph.add_node("check_rlm_cache", runner.check_rlm_cache)
    graph.add_node("select_pairwise_candidates", runner.select_pairwise_candidates)
    graph.add_node("run_rlm_fit_analysis", runner.run_rlm_fit_analysis)
    graph.add_node("store_analysis", runner.store_analysis)
    graph.add_node("aggregate_results", runner.aggregate_results)
    graph.add_node("generate_daily_report", runner.generate_daily_report)

    graph.add_edge(START, "ingest_inputs")
    graph.add_edge("ingest_inputs", "fetch_job_page")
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
    graph.add_edge("render_normalized_txt", "materialize_supabase_inputs")
    graph.add_edge("materialize_supabase_inputs", "check_rlm_cache")
    graph.add_edge("check_rlm_cache", "select_pairwise_candidates")
    graph.add_edge("select_pairwise_candidates", "run_rlm_fit_analysis")
    graph.add_edge("run_rlm_fit_analysis", "store_analysis")
    graph.add_edge("store_analysis", "aggregate_results")
    graph.add_edge("aggregate_results", "generate_daily_report")
    graph.add_edge("generate_daily_report", END)
    return graph.compile()
