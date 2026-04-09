-- Product/session layer for the Vercel + worker architecture

create extension if not exists pgcrypto;

create table if not exists public.app_batches (
    id uuid primary key default gen_random_uuid(),
    status text not null default 'pending',
    input_urls jsonb not null default '[]'::jsonb,
    current_step text null,
    created_at timestamptz not null default timezone('utc', now()),
    updated_at timestamptz not null default timezone('utc', now())
);

create table if not exists public.app_batch_jobs (
    id uuid primary key default gen_random_uuid(),
    batch_id uuid not null references public.app_batches(id) on delete cascade,
    original_url text not null,
    ingest_status text not null default 'pending',
    needs_paste_fallback boolean not null default false,
    pasted_text_submitted boolean not null default false,
    resolution_status text not null default 'pending',
    failure_reason text null,
    order_index integer not null default 0,
    created_at timestamptz not null default timezone('utc', now()),
    updated_at timestamptz not null default timezone('utc', now())
);

create table if not exists public.app_batch_events (
    id uuid primary key default gen_random_uuid(),
    batch_id uuid not null references public.app_batches(id) on delete cascade,
    job_id uuid null references public.app_batch_jobs(id) on delete set null,
    event_type text not null,
    payload jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default timezone('utc', now())
);

create table if not exists public.app_batch_outputs (
    id uuid primary key default gen_random_uuid(),
    batch_id uuid not null references public.app_batches(id) on delete cascade,
    output_type text not null,
    content jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default timezone('utc', now())
);

create index if not exists app_batches_status_idx on public.app_batches(status);
create index if not exists app_batch_jobs_batch_idx on public.app_batch_jobs(batch_id);
create index if not exists app_batch_events_batch_idx on public.app_batch_events(batch_id);
create index if not exists app_batch_outputs_batch_idx on public.app_batch_outputs(batch_id);
