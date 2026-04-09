from __future__ import annotations

import hashlib
from datetime import datetime, UTC
from pathlib import Path
from urllib.parse import urlparse


def generate_run_id() -> str:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"run_{timestamp}"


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


def make_job_id(run_id: str, url: str) -> str:
    parsed = urlparse(url)
    slug = parsed.path.strip("/").replace("/", "-") or "job"
    digest = hashlib.sha1(f"{run_id}:{url}".encode("utf-8")).hexdigest()[:10]
    return f"{slug[:40]}-{digest}"
