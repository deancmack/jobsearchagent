from __future__ import annotations

import re

from bs4 import BeautifulSoup


JUNK_PATTERNS = [
    re.compile(r"cookie", re.IGNORECASE),
    re.compile(r"privacy", re.IGNORECASE),
    re.compile(r"terms", re.IGNORECASE),
    re.compile(r"sign in", re.IGNORECASE),
    re.compile(r"subscribe", re.IGNORECASE),
]


def extract_clean_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "form"]):
        tag.decompose()
    for selector in ["nav", "footer", "header", "aside"]:
        for tag in soup.select(selector):
            tag.decompose()

    lines: list[str] = []
    for raw_line in soup.get_text("\n").splitlines():
        line = re.sub(r"\s+", " ", raw_line).strip()
        if not line:
            continue
        if any(pattern.search(line) for pattern in JUNK_PATTERNS) and len(line) < 140:
            continue
        lines.append(line)

    deduped: list[str] = []
    seen: set[str] = set()
    for line in lines:
        key = line.lower()
        if key in seen:
            continue
        deduped.append(line)
        seen.add(key)
    return "\n".join(deduped)
