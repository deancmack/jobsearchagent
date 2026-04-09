from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from job_search_agent.schemas import FetchMetadata, JobRuntimeState, NormalizedJob


@dataclass(slots=True)
class UpstreamSupabaseTableNames:
    source_records: str = "job_source_records"
    clean_text_records: str = "job_clean_text"
    normalized_documents: str = "job_normalized_documents"
    candidate_context_documents: str = "candidate_context_documents"
    rlm_context_documents: str = "rlm_context_documents"
    rlm_role_documents: str = "rlm_role_documents"


class SupabasePipelineMaterializer:
    """
    Writes upstream ingest/extract/normalize outputs into Supabase DB1.

    This is the bridge between the cheap deterministic pipeline (fetch + soup + normalize)
    and the downstream RLM workflow. LangGraph should call this after validation/rendering
    so Supabase becomes the canonical substrate for accepted job documents and candidate context.
    """

    def __init__(self, supabase_client: Any, *, tables: UpstreamSupabaseTableNames | None = None) -> None:
        self.supabase_client = supabase_client
        self.tables = tables or UpstreamSupabaseTableNames()

    def materialize_job_inputs(
        self,
        *,
        run_id: str,
        job_id: str,
        runtime: JobRuntimeState,
        fetch_metadata: FetchMetadata | None,
        raw_html: str,
        clean_text: str,
        normalized_job: NormalizedJob,
        normalized_txt: str,
    ) -> None:
        self._upsert_source_record(
            run_id=run_id,
            job_id=job_id,
            runtime=runtime,
            fetch_metadata=fetch_metadata,
            raw_html=raw_html,
        )
        self._upsert_clean_text_record(
            run_id=run_id,
            job_id=job_id,
            clean_text=clean_text,
            runtime=runtime,
        )
        self._upsert_normalized_document(
            run_id=run_id,
            job_id=job_id,
            normalized_job=normalized_job,
            normalized_txt=normalized_txt,
        )
        self._upsert_rlm_role_document(
            run_id=run_id,
            job_id=job_id,
            normalized_job=normalized_job,
            normalized_txt=normalized_txt,
        )

    def materialize_candidate_context(
        self,
        *,
        run_id: str,
        candidate_profile_bundle: str,
        profile_label: str = "candidate_profile_bundle",
    ) -> None:
        content = candidate_profile_bundle.strip()
        if not content:
            return
        fingerprint = self._fingerprint(content)
        payload = {
            "run_id": run_id,
            "document_key": profile_label,
            "document_type": "candidate_profile_bundle",
            "content": content,
            "fingerprint": fingerprint,
            "metadata": {"source": "profile_dir_bundle"},
        }
        self.supabase_client.table(self.tables.candidate_context_documents).upsert(
            payload,
            on_conflict="run_id,document_key",
        ).execute()
        self.supabase_client.table(self.tables.rlm_context_documents).upsert(
            {
                "run_id": run_id,
                "document_id": profile_label,
                "name": "Candidate Profile Bundle",
                "content": content,
                "kind": "support",
                "metadata": {"fingerprint": fingerprint, "document_type": "candidate_profile_bundle"},
            },
            on_conflict="run_id,document_id",
        ).execute()

    def _upsert_source_record(
        self,
        *,
        run_id: str,
        job_id: str,
        runtime: JobRuntimeState,
        fetch_metadata: FetchMetadata | None,
        raw_html: str,
    ) -> None:
        raw_html_hash = self._fingerprint(raw_html) if raw_html else None
        payload = {
            "run_id": run_id,
            "job_id": job_id,
            "source_url": runtime.url,
            "input_kind": runtime.input_kind,
            "source_path": runtime.source_path,
            "fetch_metadata": fetch_metadata.model_dump(mode="json") if fetch_metadata else {},
            "fetch_success": bool(fetch_metadata.fetch_success) if fetch_metadata else runtime.input_kind == "pasted",
            "raw_html": raw_html,
            "raw_html_hash": raw_html_hash,
            "runtime_state": runtime.model_dump(mode="json"),
        }
        self.supabase_client.table(self.tables.source_records).upsert(
            payload,
            on_conflict="run_id,job_id",
        ).execute()

    def _upsert_clean_text_record(
        self,
        *,
        run_id: str,
        job_id: str,
        clean_text: str,
        runtime: JobRuntimeState,
    ) -> None:
        payload = {
            "run_id": run_id,
            "job_id": job_id,
            "clean_text": clean_text,
            "clean_text_hash": self._fingerprint(clean_text) if clean_text else None,
            "extractor_version": "bs4_extract_clean_text_v1",
            "metadata": {
                "input_kind": runtime.input_kind,
                "source_path": runtime.source_path,
            },
        }
        self.supabase_client.table(self.tables.clean_text_records).upsert(
            payload,
            on_conflict="run_id,job_id",
        ).execute()

    def _upsert_normalized_document(
        self,
        *,
        run_id: str,
        job_id: str,
        normalized_job: NormalizedJob,
        normalized_txt: str,
    ) -> None:
        payload = {
            "run_id": run_id,
            "job_id": job_id,
            "job_title": normalized_job.job_title,
            "company": normalized_job.company,
            "location": normalized_job.location,
            "validation_status": normalized_job.validation_status,
            "dedupe_fingerprint": normalized_job.dedupe_fingerprint,
            "normalized_json": normalized_job.model_dump(mode="json"),
            "normalized_txt": normalized_txt,
            "normalized_txt_hash": self._fingerprint(normalized_txt) if normalized_txt else None,
            "metadata": {
                "source_type": normalized_job.source_type,
                "extraction_confidence": normalized_job.extraction_confidence,
                "parse_warnings": normalized_job.parse_warnings,
                "missing_fields": normalized_job.missing_fields,
                "rejection_reasons": normalized_job.rejection_reasons,
            },
        }
        self.supabase_client.table(self.tables.normalized_documents).upsert(
            payload,
            on_conflict="run_id,job_id",
        ).execute()

    def _upsert_rlm_role_document(
        self,
        *,
        run_id: str,
        job_id: str,
        normalized_job: NormalizedJob,
        normalized_txt: str,
    ) -> None:
        payload = {
            "run_id": run_id,
            "job_id": job_id,
            "name": normalized_job.job_title or job_id,
            "content": normalized_txt,
            "metadata": {
                "company": normalized_job.company,
                "location": normalized_job.location,
                "validation_status": normalized_job.validation_status,
                "dedupe_fingerprint": normalized_job.dedupe_fingerprint,
                "normalized_txt_hash": self._fingerprint(normalized_txt) if normalized_txt else None,
            },
        }
        self.supabase_client.table(self.tables.rlm_role_documents).upsert(
            payload,
            on_conflict="run_id,job_id",
        ).execute()

    @staticmethod
    def _fingerprint(content: str) -> str:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()


class NullPipelineMaterializer:
    """
    No-op default so the local desktop flow can still run without Supabase configured.
    """

    def materialize_job_inputs(
        self,
        *,
        run_id: str,
        job_id: str,
        runtime: JobRuntimeState,
        fetch_metadata: FetchMetadata | None,
        raw_html: str,
        clean_text: str,
        normalized_job: NormalizedJob,
        normalized_txt: str,
    ) -> None:
        return None

    def materialize_candidate_context(
        self,
        *,
        run_id: str,
        candidate_profile_bundle: str,
        profile_label: str = "candidate_profile_bundle",
    ) -> None:
        return None


def pretty_json(value: Any) -> str:
    return json.dumps(value, indent=2, sort_keys=True)
