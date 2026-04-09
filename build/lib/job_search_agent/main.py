from __future__ import annotations

import argparse
from pathlib import Path

from job_search_agent.config import Settings
from job_search_agent.graph import PipelineRunner, build_graph
from job_search_agent.rlm_adapter import StubRLMAdapter
from job_search_agent.storage import StorageManager


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the Job Search Agent MVP")
    parser.add_argument("--input-file", required=True, help="Path to a text file containing one job URL per line.")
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


def main() -> int:
    parser = build_arg_parser()
    args = parser.parse_args()

    project_root = Path(args.project_root).resolve()
    settings = Settings.from_project_root(project_root)
    storage = StorageManager(project_root)
    adapter = StubRLMAdapter()
    runner = PipelineRunner(settings=settings, storage=storage, adapter=adapter)
    graph = build_graph(runner)

    result = graph.invoke(
        {
            "input_file": str(Path(args.input_file).resolve()),
            "profile_dir": str((project_root / args.profile_dir).resolve()),
        }
    )
    print(f"Run ID: {result['run_id']}")
    print(f"Report: {result['report_path']}")
    print(f"Accepted jobs: {len(result['run_manifest'].accepted_job_ids)}")
    print(f"Rejected jobs: {len(result['run_manifest'].rejected_job_ids)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
