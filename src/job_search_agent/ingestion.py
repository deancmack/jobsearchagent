from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, UTC
from pathlib import Path
from urllib.parse import urlparse


CONTINUATION_SPLIT_MARKER = "Next Job Description"


@dataclass(slots=True)
class PastedJobInput:
    path: Path
    content: str
    source_url: str | None = None


def generate_run_id() -> str:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"run_{timestamp}"


def generate_continuation_run_id(previous_run_id: str) -> str:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{previous_run_id}__cont_{timestamp}"


def load_urls_from_file(path: Path) -> list[str]:
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    urls = [line for line in lines if line and not line.startswith("#")]
    seen: set[str] = set()
    deduped: list[str] = []
    for url in urls:
        if url not in seen:
            deduped.append(url)
            seen.add(url)
    return deduped


def load_pasted_jobs_from_dir(path: Path) -> list[PastedJobInput]:
    if not path.exists() or not path.is_dir():
        raise FileNotFoundError(f"Pasted input directory not found: {path}")

    candidates = [candidate for candidate in sorted(path.iterdir()) if candidate.is_file() and candidate.suffix.lower() in {".txt", ".md"}]
    jobs: list[PastedJobInput] = []
    for candidate in candidates:
        raw_text = candidate.read_text(encoding="utf-8").strip()
        if not raw_text:
            continue
        source_url, content = _extract_source_url(raw_text)
        jobs.append(PastedJobInput(path=candidate, content=content.strip(), source_url=source_url))
    return jobs


def split_pasted_job_blob(raw_text: str, marker: str = CONTINUATION_SPLIT_MARKER) -> list[str]:
    parts = [part.strip() for part in raw_text.split(marker)]
    return [part for part in parts if part]



def parse_pasted_job_blob(path: Path, marker: str = CONTINUATION_SPLIT_MARKER) -> list[tuple[str | None, str]]:
    raw_text = path.read_text(encoding="utf-8")
    jobs: list[tuple[str | None, str]] = []
    for chunk in split_pasted_job_blob(raw_text, marker=marker):
        source_url, content = _extract_source_url(chunk)
        cleaned = content.strip()
        if cleaned:
            jobs.append((source_url, cleaned))
    return jobs



def make_job_id(run_id: str, source_key: str) -> str:
    parsed = urlparse(source_key)
    path_or_name = parsed.path.strip("/") if parsed.scheme else source_key.strip()
    slug_source = path_or_name.replace("/", "-") or parsed.netloc or "job"
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", slug_source).strip("-") or "job"
    digest = hashlib.sha1(f"{run_id}:{source_key}".encode("utf-8")).hexdigest()[:10]
    return f"{slug[:40]}-{digest}"



def _extract_source_url(raw_text: str) -> tuple[str | None, str]:
    lines = raw_text.splitlines()
    content_lines = list(lines)
    source_url: str | None = None

    for index, line in enumerate(lines[:5]):
        stripped = line.strip()
        match = re.match(r"^(source\s+url|url|source)\s*:\s*(https?://\S+)\s*$", stripped, re.IGNORECASE)
        if match:
            source_url = match.group(2)
            content_lines.pop(index)
            break

    content = "\n".join(content_lines).strip()
    return source_url, content
