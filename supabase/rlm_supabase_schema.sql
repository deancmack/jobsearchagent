-- Supabase schema for DB-backed RLM workflow
-- Apply with the Supabase SQL editor or your migration runner.

create extension if not exists pgcrypto;

create table if not exists public.rlm_context_documents (
    id uuid primary key default gen_random_uuid(),
    run_id text not null,
    document_id text not null,
    name text not null,
    content text not null,
    kind text not null default 'support',
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default timezone('utc', now())
);

create unique index if not exists rlm_context_documents_run_document_uidx
    on public.rlm_context_documents (run_id, document_id);
create index if not exists rlm_context_documents_run_idx
    on public.rlm_context_documents (run_id);

create table if not exists public.rlm_role_documents (
    id uuid primary key default gen_random_uuid(),
    run_id text not null,
    job_id text not null,
    name text not null,
    content text not null,
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default timezone('utc', now())
);

create unique index if not exists rlm_role_documents_run_job_uidx
    on public.rlm_role_documents (run_id, job_id);
create index if not exists rlm_role_documents_run_idx
    on public.rlm_role_documents (run_id);

create table if not exists public.rlm_role_artifacts (
    id uuid primary key default gen_random_uuid(),
    run_id text not null,
    job_id text not null,
    role_name text not null,
    cache_key text not null,
    artifact_type text not null check (artifact_type in ('analysis', 'critique', 'revision', 'memory', 'scorecard')),
    content text not null,
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default timezone('utc', now())
);

create index if not exists rlm_role_artifacts_cache_job_idx
    on public.rlm_role_artifacts (cache_key, job_id);
create index if not exists rlm_role_artifacts_run_job_idx
    on public.rlm_role_artifacts (run_id, job_id);
create index if not exists rlm_role_artifacts_type_idx
    on public.rlm_role_artifacts (artifact_type);

create table if not exists public.rlm_role_artifact_bundles (
    id uuid primary key default gen_random_uuid(),
    run_id text not null,
    job_id text not null,
    role_name text not null,
    cache_key text not null,
    support_context_fingerprint text not null,
    analysis text not null,
    critique text not null,
    revision text not null,
    memory text not null,
    scorecard_text text not null,
    scorecard_json jsonb not null default '{}'::jsonb,
    weighted_score double precision not null default 0,
    confidence double precision not null default 0,
    artifact_rows_json jsonb not null default '[]'::jsonb,
    source text not null default 'fresh',
    created_at timestamptz not null default timezone('utc', now()),
    updated_at timestamptz not null default timezone('utc', now())
);

create unique index if not exists rlm_role_artifact_bundles_cache_job_uidx
    on public.rlm_role_artifact_bundles (cache_key, job_id);
create index if not exists rlm_role_artifact_bundles_run_idx
    on public.rlm_role_artifact_bundles (run_id);
create index if not exists rlm_role_artifact_bundles_weighted_idx
    on public.rlm_role_artifact_bundles (weighted_score desc);

create table if not exists public.rlm_pairwise_comparisons (
    id uuid primary key default gen_random_uuid(),
    run_id text not null,
    left_job_id text not null,
    right_job_id text not null,
    left_role_name text not null,
    right_role_name text not null,
    left_artifact_row_ids jsonb not null default '[]'::jsonb,
    right_artifact_row_ids jsonb not null default '[]'::jsonb,
    comparison_text text not null,
    created_at timestamptz not null default timezone('utc', now())
);

create index if not exists rlm_pairwise_comparisons_run_idx
    on public.rlm_pairwise_comparisons (run_id);
create index if not exists rlm_pairwise_comparisons_jobs_idx
    on public.rlm_pairwise_comparisons (left_job_id, right_job_id);

create table if not exists public.rlm_final_rankings (
    id uuid primary key default gen_random_uuid(),
    run_id text not null,
    final_synthesis text not null,
    role_artifacts_json jsonb not null default '[]'::jsonb,
    pairwise_comparisons_json jsonb not null default '[]'::jsonb,
    top_job_ids jsonb not null default '[]'::jsonb,
    created_at timestamptz not null default timezone('utc', now())
);

create index if not exists rlm_final_rankings_run_idx
    on public.rlm_final_rankings (run_id);

create or replace function public.set_updated_at()
returns trigger as $$
begin
    new.updated_at = timezone('utc', now());
    return new;
end;
$$ language plpgsql;

DROP TRIGGER IF EXISTS rlm_role_artifact_bundles_set_updated_at ON public.rlm_role_artifact_bundles;
create trigger rlm_role_artifact_bundles_set_updated_at
before update on public.rlm_role_artifact_bundles
for each row
execute function public.set_updated_at();
