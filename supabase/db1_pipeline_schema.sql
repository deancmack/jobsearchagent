-- Supabase DB1 schema for the non-LLM upstream pipeline.
-- This is the canonical ingest/extract/normalize substrate that LangGraph materializes
-- before the downstream RLM workflow runs.

create extension if not exists pgcrypto;

create table if not exists public.job_source_records (
    id uuid primary key default gen_random_uuid(),
    run_id text not null,
    job_id text not null,
    source_url text not null,
    input_kind text not null,
    source_path text null,
    fetch_metadata jsonb not null default '{}'::jsonb,
    fetch_success boolean not null default false,
    raw_html text not null default '',
    raw_html_hash text null,
    runtime_state jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default timezone('utc', now()),
    updated_at timestamptz not null default timezone('utc', now())
);

create unique index if not exists job_source_records_run_job_uidx
    on public.job_source_records (run_id, job_id);
create index if not exists job_source_records_run_idx
    on public.job_source_records (run_id);
create index if not exists job_source_records_source_url_idx
    on public.job_source_records (source_url);
create index if not exists job_source_records_raw_html_hash_idx
    on public.job_source_records (raw_html_hash);

create table if not exists public.job_clean_text (
    id uuid primary key default gen_random_uuid(),
    run_id text not null,
    job_id text not null,
    clean_text text not null,
    clean_text_hash text null,
    extractor_version text not null,
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default timezone('utc', now()),
    updated_at timestamptz not null default timezone('utc', now())
);

create unique index if not exists job_clean_text_run_job_uidx
    on public.job_clean_text (run_id, job_id);
create index if not exists job_clean_text_hash_idx
    on public.job_clean_text (clean_text_hash);

create table if not exists public.job_normalized_documents (
    id uuid primary key default gen_random_uuid(),
    run_id text not null,
    job_id text not null,
    job_title text not null default '',
    company text not null default '',
    location text not null default '',
    validation_status text not null default 'rejected',
    dedupe_fingerprint text not null,
    normalized_json jsonb not null default '{}'::jsonb,
    normalized_txt text not null default '',
    normalized_txt_hash text null,
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default timezone('utc', now()),
    updated_at timestamptz not null default timezone('utc', now())
);

create unique index if not exists job_normalized_documents_run_job_uidx
    on public.job_normalized_documents (run_id, job_id);
create index if not exists job_normalized_documents_validation_idx
    on public.job_normalized_documents (validation_status);
create index if not exists job_normalized_documents_dedupe_idx
    on public.job_normalized_documents (dedupe_fingerprint);
create index if not exists job_normalized_documents_txt_hash_idx
    on public.job_normalized_documents (normalized_txt_hash);

create table if not exists public.candidate_context_documents (
    id uuid primary key default gen_random_uuid(),
    run_id text not null,
    document_key text not null,
    document_type text not null,
    content text not null,
    fingerprint text not null,
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default timezone('utc', now()),
    updated_at timestamptz not null default timezone('utc', now())
);

create unique index if not exists candidate_context_documents_run_key_uidx
    on public.candidate_context_documents (run_id, document_key);
create index if not exists candidate_context_documents_fingerprint_idx
    on public.candidate_context_documents (fingerprint);

-- Downstream bridge tables used by the RLM workflow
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

create or replace function public.set_updated_at()
returns trigger as $$
begin
    new.updated_at = timezone('utc', now());
    return new;
end;
$$ language plpgsql;

DROP TRIGGER IF EXISTS job_source_records_set_updated_at ON public.job_source_records;
create trigger job_source_records_set_updated_at
before update on public.job_source_records
for each row
execute function public.set_updated_at();

DROP TRIGGER IF EXISTS job_clean_text_set_updated_at ON public.job_clean_text;
create trigger job_clean_text_set_updated_at
before update on public.job_clean_text
for each row
execute function public.set_updated_at();

DROP TRIGGER IF EXISTS job_normalized_documents_set_updated_at ON public.job_normalized_documents;
create trigger job_normalized_documents_set_updated_at
before update on public.job_normalized_documents
for each row
execute function public.set_updated_at();

DROP TRIGGER IF EXISTS candidate_context_documents_set_updated_at ON public.candidate_context_documents;
create trigger candidate_context_documents_set_updated_at
before update on public.candidate_context_documents
for each row
execute function public.set_updated_at();
