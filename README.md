# jobsearchagent

A DB-backed job search pipeline that:

- ingests job URLs or pasted job descriptions
- extracts and normalizes them with deterministic parsing + BeautifulSoup
- orchestrates the workflow with LangGraph
- stores upstream and downstream artifacts in Supabase
- runs a multi-stage RLM ranking workflow with caching, pairwise comparison, and final synthesis

## Current status

This repo now supports the full end-to-end path:

- upstream Supabase materialization
- DB-backed RLM artifact persistence
- pairwise comparison persistence
- final ranking persistence
- markdown report generation with richer RLM-native output

## Architecture

### Upstream pipeline

1. **Input ingestion**
   - URL list via `--input-file`
   - pasted `.txt` / `.md` descriptions via `--pasted-dir`
   - continuation mode via `--continue-run` + `--pasted-file`

2. **Fetch + extract + normalize**
   - fetch HTML job pages
   - extract clean text with BeautifulSoup
   - normalize job metadata and content into structured records
   - validate accepted vs rejected jobs

3. **Supabase DB1 materialization**
   - `job_source_records`
   - `job_clean_text`
   - `job_normalized_documents`
   - `candidate_context_documents`
   - bridge tables for RLM input:
     - `rlm_context_documents`
     - `rlm_role_documents`

### Downstream RLM workflow

For accepted jobs, the DB-backed RLM workflow can:

- check cached bundles
- analyze uncached roles
- critique and revise analyses
- extract memory + scorecards
- persist role artifact bundles
- run pairwise comparisons
- produce final ranking synthesis
- write downstream rows to:
  - `rlm_role_artifacts`
  - `rlm_role_artifact_bundles`
  - `rlm_pairwise_comparisons`
  - `rlm_final_rankings`

### Orchestration

LangGraph orchestrates the pipeline stages, including:

- ingest
- fetch
- extract
- normalize
- validate
- render normalized text
- materialize Supabase inputs
- check RLM cache
- select pairwise candidates
- run fit analysis
- store analysis
- aggregate results
- generate markdown report

## Repo structure

```text
src/job_search_agent/
  config.py
  extractor.py
  fetcher.py
  graph.py
  ingestion.py
  llm_client.py
  main.py
  normalization.py
  ranking.py
  renderer.py
  report_writer.py
  rlm_adapter.py
  rlm_service.py
  rlm_supabase_workflow.py
  schemas.py
  storage.py
  supabase_materializer.py
  validation.py

supabase/
  db1_pipeline_schema.sql
  rlm_supabase_schema.sql

tests/
```

## Requirements

- Python 3.11+
- Supabase project
- OpenAI API key for DB-backed RLM workflow

## Install

```bash
python3 -m pip install -e .
```

## Environment variables

The app reads config from environment variables.

Required for Supabase-backed execution:

```bash
SUPABASE_URL=...
SUPABASE_KEY=...
OPENAI_API_KEY=...
USE_SUPABASE_RLM_WORKFLOW=true
```

Optional:

```bash
OPENAI_MODEL=gpt-4.1
```

### Local convenience

A local `.env.local` file works well for development. Example:

```env
SUPABASE_URL=your_supabase_url
SUPABASE_KEY=your_supabase_service_role_key
OPENAI_API_KEY=your_openai_api_key
USE_SUPABASE_RLM_WORKFLOW=true
```

Load it into the current shell with:

```bash
set -a; source .env.local; set +a
```

## Supabase setup

Apply both schema files to your Supabase project in this order:

1. `supabase/db1_pipeline_schema.sql`
2. `supabase/rlm_supabase_schema.sql`

## Run the pipeline

### URL input

```bash
PYTHONPATH=src python3 -u -m job_search_agent --input-file data/inputs/sample_urls.txt --profile-dir profiles --project-root .
```

### Pasted descriptions

```bash
PYTHONPATH=src python3 -u -m job_search_agent --pasted-dir path/to/pasted_jobs_dir --profile-dir profiles --project-root .
```

### Continuation mode

```bash
PYTHONPATH=src python3 -u -m job_search_agent --continue-run RUN_ID --pasted-file path/to/continuation_blob.txt --profile-dir profiles --project-root .
```

## Output

Local outputs are written under `data/`, including:

- reports
- manifests
- normalized JSON
- normalized text
- clean text
- analysis artifacts

The markdown report now includes richer RLM-native output when DB-backed mode is enabled, including:

- final synthesis
- per-role scorecard details
- memory summaries
- pairwise comparison highlights

## Notes

- `USE_SUPABASE_RLM_WORKFLOW=false` still allows upstream Supabase materialization, but it uses the legacy per-job adapter path for analysis.
- `USE_SUPABASE_RLM_WORKFLOW=true` enables the DB-backed RLM workflow.
- SSH git auth ended up being the cleanest way to push this repo to GitHub.

## Next likely work

- improve README screenshots/examples
- add a real web/API surface for Vercel-facing usage
- refine report presentation
- add stronger test coverage around DB-backed runtime paths
