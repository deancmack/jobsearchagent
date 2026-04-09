from __future__ import annotations

from datetime import datetime, UTC
from time import sleep

import requests

from job_search_agent.schemas import FetchMetadata


BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
}


def _build_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(BROWSER_HEADERS)
    return session


def fetch_job_page(url: str, timeout_seconds: int) -> tuple[str, FetchMetadata]:
    session = _build_session()
    last_error: requests.RequestException | None = None

    for attempt in range(3):
        fetched_at = datetime.now(UTC)
        try:
            response = session.get(url, timeout=timeout_seconds, allow_redirects=True)
            response.raise_for_status()
            text = response.text
            if text and len(text.strip()) > 500:
                return text, FetchMetadata(
                    source_url=url,
                    fetched_at=fetched_at,
                    http_status=response.status_code,
                    final_url=str(response.url),
                    fetch_success=True,
                    fetch_method=f"requests_get_attempt_{attempt + 1}",
                )
        except requests.RequestException as exc:
            last_error = exc
        if attempt < 2:
            sleep(1.5 * (attempt + 1))

    exc = last_error
    final_url = str(exc.response.url) if exc is not None and exc.response is not None else None
    status = exc.response.status_code if exc is not None and exc.response is not None else None
    return "", FetchMetadata(
        source_url=url,
        fetched_at=datetime.now(UTC),
        http_status=status,
        final_url=final_url,
        fetch_success=False,
        fetch_method="requests_get_retry_failed",
        fetch_error=str(exc) if exc is not None else "Fetch returned insufficient content after retries",
    )
