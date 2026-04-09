from __future__ import annotations

import argparse
from pathlib import Path

from job_search_agent.config import Settings
from job_search_agent.graph import PipelineRunner, build_graph
from job_search_agent.llm_client import EchoLLMCompletionClient, OpenAIResponsesLLMClient
from job_search_agent.rlm_adapter import StubRLMAdapter
from job_search_agent.rlm_service import RLMPipelineService
from job_search_agent.rlm_supabase_workflow import SupabaseClientFactory
from job_search_agent.storage import StorageManager
from job_search_agent.supabase_materializer import NullPipelineMaterializer, SupabasePipelineMaterializer


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the Job Search Agent MVP")
    parser.add_argument(
        "--input-file",
        help="Path to a text file containing one job URL per line.",
    )
    parser.add_argument(
        "--pasted-dir",
        help="Path to a directory of pasted .txt/.md job descriptions.",
    )
    parser.add_argument(
        "--continue-run",
        help="Continue a previous URL-based run by carrying forward accepted jobs and adding pasted job descriptions from --pasted-file.",
    )
    parser.add_argument(
        "--pasted-file",
        help='Path to a file containing one or more pasted job descriptions separated by the exact marker "Next Job Description".',
    )
    parser.add_argument(
        "--profile-dir",
        default="profiles",
        help="Directory containing candidate profile bundle files used by the RLM adapter.",
    )
    parser.add_argument(
        "--project-root",
        default=".",
        help="Project root for data and profiles directories. Defaults to the current working directory.",
    )
    return parser



def _validate_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    using_continue = bool(args.continue_run)
    basic_inputs = [value for value in (args.input_file, args.pasted_dir) if value]

    if using_continue:
        if basic_inputs:
            parser.error("--continue-run cannot be combined with --input-file or --pasted-dir")
        if not args.pasted_file:
            parser.error("--continue-run requires --pasted-file")
        return

    if args.pasted_file:
        parser.error("--pasted-file is only valid together with --continue-run")
    if len(basic_inputs) != 1:
        parser.error("Provide exactly one of --input-file or --pasted-dir")



def _print_rejected_ingest_guidance(result: dict, project_root: Path) -> None:
    normalized_jobs = result.get("normalized_jobs", {})
    rejected_fetch_urls: list[str] = []
    for job_id in result["run_manifest"].rejected_job_ids:
        job = normalized_jobs.get(job_id)
        if not job:
            continue
        warnings = [warning.lower() for warning in getattr(job, "parse_warnings", [])]
        reasons = [reason.lower() for reason in getattr(job, "rejection_reasons", [])]
        if any("fetch failed" in warning for warning in warnings) or any("fetch failed" in reason for reason in reasons):
            rejected_fetch_urls.append(job.source_url)

    if not rejected_fetch_urls:
        return

    continuation_blob = project_root / "data" / "inputs" / f"{result['run_id']}_continuation_blob.txt"
    print()
    print("Some jobs failed to ingest from URL.")
    print('Next step: paste the rejected job descriptions into one file separated by the exact text "Next Job Description".')
    print("Then rerun with continuation mode:")
    print(
        f'PYTHONPATH=src python -m job_search_agent --continue-run {result["run_id"]} --pasted-file "{continuation_blob}" --profile-dir profiles'
    )
    print("The following job description URLs were rejected:")
    for url in rejected_fetch_urls:
        print(f"- {url}")



def _build_llm_client(settings: Settings):
    if settings.use_supabase_rlm_workflow:
        try:
            client = OpenAIResponsesLLMClient()
            print("[startup] LLM client: OpenAIResponsesLLMClient")
            return client
        except RuntimeError as exc:
            print(f"[startup] LLM client fallback: EchoLLMCompletionClient ({exc})")
            return EchoLLMCompletionClient()
    print("[startup] LLM client: EchoLLMCompletionClient (DB-backed workflow disabled)")
    return EchoLLMCompletionClient()



def _build_runtime_components(settings: Settings):
    adapter = StubRLMAdapter()
    llm_client = _build_llm_client(settings)
    print(f"[startup] Supabase configured: {'yes' if settings.has_supabase else 'no'}")
    print(f"[startup] DB-backed RLM workflow requested: {'yes' if settings.use_supabase_rlm_workflow else 'no'}")
    if settings.has_supabase:
        supabase_client = SupabaseClientFactory.create(url=settings.supabase_url or "", key=settings.supabase_key or "")
        materializer = SupabasePipelineMaterializer(supabase_client)
        rlm_service = RLMPipelineService(
            adapter=adapter,
            supabase_client=supabase_client,
            llm_client=llm_client,
            use_supabase_workflow=settings.use_supabase_rlm_workflow,
        )
        print("[startup] Materializer: SupabasePipelineMaterializer")
        print(f"[startup] RLM service DB mode active: {'yes' if rlm_service.should_use_supabase_workflow() else 'no'}")
        return adapter, materializer, rlm_service

    print("[startup] Materializer: NullPipelineMaterializer")
    rlm_service = RLMPipelineService(adapter=adapter, llm_client=llm_client)
    print(f"[startup] RLM service DB mode active: {'yes' if rlm_service.should_use_supabase_workflow() else 'no'}")
    return adapter, NullPipelineMaterializer(), rlm_service



def main() -> int:
    parser = build_arg_parser()
    args = parser.parse_args()
    _validate_args(parser, args)

    project_root = Path(args.project_root).resolve()
    settings = Settings.from_project_root(project_root)
    storage = StorageManager(project_root)
    adapter, materializer, rlm_service = _build_runtime_components(settings)
    runner = PipelineRunner(
        settings=settings,
        storage=storage,
        adapter=adapter,
        materializer=materializer,
        rlm_service=rlm_service,
    )
    graph = build_graph(runner)

    payload = {
        "profile_dir": str((project_root / args.profile_dir).resolve()),
    }
    if args.input_file:
        payload["input_file"] = str(Path(args.input_file).resolve())
    if args.pasted_dir:
        payload["pasted_dir"] = str(Path(args.pasted_dir).resolve())
    if args.continue_run:
        payload["continue_run"] = args.continue_run
        payload["pasted_file"] = str(Path(args.pasted_file).resolve())

    result = graph.invoke(payload)
    print(f"Run ID: {result['run_id']}")
    print(f"Report: {result['report_path']}")
    print(f"Accepted jobs: {len(result['run_manifest'].accepted_job_ids)}")
    print(f"Rejected jobs: {len(result['run_manifest'].rejected_job_ids)}")
    if args.input_file:
        _print_rejected_ingest_guidance(result, project_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
