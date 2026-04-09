# jobsearchagent Architecture

This project is **not** intended to remain a Python-only local pipeline.

## Product architecture goal

The intended build is a split system with these roles:

- **Vercel-hosted interactive frontend**
  - the user enters job links in the web app
  - the web app displays progress and final text output
  - if some links fail / are rejected during scraping, the web app sequentially prompts the user to paste the job descriptions for those failed links
  - the web app continues until all failed links have either been replaced with pasted descriptions or skipped

- **Supabase-hosted database / application state**
  - canonical store for upstream job intake / extracted text / normalized documents
  - canonical store for downstream RLM artifacts, pairwise comparisons, and final rankings
  - canonical store for product/session state such as batches, job status, events, and final outputs

- **LangGraph orchestration**
  - manage the workflow stages and state transitions
  - coordinate scraped URLs, pasted fallback descriptions, normalization, cache checks, analysis, pairwise comparisons, and final synthesis
  - support pause/resume around failed ingest/fetch jobs that require user-pasted fallback text

- **Python worker execution layer**
  - runs the heavy workflow in production
  - must live outside pure Vercel serverless execution
  - should be deployed explicitly (Claude recommended Modal first; Railway/Fly/FastAPI are acceptable alternatives)

## Intended user flow

1. User opens the Vercel web app.
2. User pastes a batch of job links.
3. System attempts scrape/extract/normalize.
4. If one or more links fail or are rejected due to ingest/fetch issues, the Vercel web app prompts the user **sequentially** to paste the job description text for each failed link.
5. Scraped jobs and pasted fallback jobs are merged into one normalized batch.
6. LangGraph orchestrates analysis across the batch.
7. The RLM workflow runs and stores artifacts in Supabase.
8. Final text output is presented back in the Vercel web app.

## Critical design correction from Claude review

The architecture is directionally correct only if the heavy Python execution layer is explicitly given a production home. "Worker/backend context" is not enough. Because this workflow includes multiple LLM calls per job, pairwise comparisons, and realistic batch runtimes of 5-30 minutes, it cannot run inside standard Vercel functions.

### Recommended deployment split

- **Vercel**
  - frontend app
  - thin API routes only
  - create batches
  - submit pasted fallback text
  - read batch status / outputs

- **Supabase**
  - upstream pipeline state
  - RLM artifacts
  - product/session state
  - Realtime event stream or polling source for long-running jobs

- **Python worker runtime**
  - Modal recommended first
  - heavy LangGraph + RLM execution happens here
  - checkpoint/resume support required

## Missing product/session tables to add

Claude recommended adding product-layer tables such as:

- `app_batches`
- `app_batch_jobs`
- `app_batch_events`
- `app_batch_outputs`

with explicit lifecycle states like:

- `pending`
- `running`
- `paused_for_input`
- `completing`
- `done`
- `failed`

## Required orchestration feature

LangGraph pause/resume must use a real checkpointer so the workflow can:

- pause when fetch/scrape fails and user fallback is needed
- persist state safely in Supabase
- resume after the user provides pasted fallback text in the web app

## Suggested repo structure

```text
job_search_agent/
├── apps/
│   └── web/
├── worker/
├── src/job_search_agent/
├── supabase/migrations/
├── profiles/
├── tests/
├── pyproject.toml
└── vercel.json
```

## Staged implementation plan

1. Add product DB layer with `supabase/migrations/003_product.sql`
2. Implement LangGraph checkpointer + pause/resume
3. Add worker API endpoint/runtime (Modal or FastAPI service)
4. Scaffold Next.js frontend and sequential failed-link fallback flow
5. Deploy Vercel app with worker URL and Supabase env vars

## Reference

Dean indicated that the `pattern-atlas` project files were the reference example workflow that should inform this project's product-shell structure.
