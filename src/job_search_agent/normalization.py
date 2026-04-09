from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from bs4 import BeautifulSoup

from job_search_agent.schemas import NormalizedJob, SalaryInfo


SECTION_LABELS = {
    "core_responsibilities": [
        "responsibilities",
        "responsibility",
        "what you'll do",
        "what you will do",
        "what you’ll do",
        "you will",
        "duties",
    ],
    "required_qualifications": [
        "requirements",
        "required qualifications",
        "qualifications",
        "what you'll bring",
        "what you will bring",
        "what you’ll bring",
        "you have",
        "must have",
    ],
    "preferred_qualifications": ["preferred qualifications", "nice to have", "preferred", "bonus points", "we prefer"],
    "benefits": ["benefits", "perks"],
}


class JobNormalizer:
    def normalize(
        self,
        *,
        job_id: str,
        run_id: str,
        source_url: str,
        final_url: str | None,
        fetched_at,
        raw_html: str,
        clean_text: str,
    ) -> NormalizedJob:
        soup = BeautifulSoup(raw_html, "html.parser") if raw_html else None
        structured = self._extract_structured_job_posting(soup)
        title_text = soup.title.string.strip() if soup and soup.title and soup.title.string else ""

        job_title = self._first_non_blank(
            structured.get("title"),
            self._extract_label_value(clean_text, "job title"),
            self._guess_job_title_from_text(clean_text),
            title_text.split("|")[0].split("-")[0].strip(),
        )
        company = self._first_non_blank(
            structured.get("company"),
            self._extract_label_value(clean_text, "company"),
            self._extract_company_from_title(title_text),
            self._meta_content(soup, "og:site_name"),
        )
        location = self._first_non_blank(
            structured.get("location"),
            self._extract_label_value(clean_text, "location"),
            self._extract_location(clean_text),
        )
        work_mode = self._extract_work_mode(clean_text)
        salary = self._extract_salary(clean_text, structured)
        role_summary = self._extract_role_summary(clean_text)
        core_responsibilities = self._extract_section_items(clean_text, "core_responsibilities")
        required_qualifications = self._extract_section_items(clean_text, "required_qualifications")
        preferred_qualifications = self._extract_section_items(clean_text, "preferred_qualifications")
        benefits = self._extract_section_items(clean_text, "benefits")
        seniority = self._extract_seniority(job_title, clean_text)
        job_type = self._extract_job_type(clean_text)

        functional_areas = self._extract_keywords(
            clean_text,
            ["sales", "marketing", "operations", "revenue", "product", "finance", "customer success", "engineering"],
        )
        domain_industry = self._extract_keywords(
            clean_text,
            ["saas", "healthcare", "fintech", "ai", "ecommerce", "consumer", "b2b", "enterprise"],
        )
        key_signals = self._extract_keywords(
            clean_text,
            ["cross-functional", "leadership", "ownership", "strategy", "execution", "stakeholder", "ambiguity"],
        )
        keywords = self._extract_top_keywords(clean_text)

        confidence, warnings = self._estimate_confidence(
            clean_text=clean_text,
            job_title=job_title,
            company=company,
            location=location,
            work_mode=work_mode,
            role_summary=role_summary,
            responsibilities=core_responsibilities,
            required_qualifications=required_qualifications,
            salary=salary,
        )

        missing_fields = [
            name
            for name, value in {
                "job_title": job_title,
                "company": company,
                "location": location,
                "role_summary": role_summary,
            }.items()
            if not value
        ]
        if not salary.present or not salary.raw_text.strip():
            missing_fields.append("salary")
        if work_mode == "unknown":
            missing_fields.append("work_mode")
        if len(core_responsibilities) < 3:
            missing_fields.append("core_responsibilities")
        if len(required_qualifications) < 2:
            missing_fields.append("required_qualifications")

        dedupe_fingerprint = hashlib.sha1(
            f"{job_title}|{company}|{location}|{source_url}".lower().encode("utf-8")
        ).hexdigest()

        return NormalizedJob(
            job_id=job_id,
            run_id=run_id,
            source_url=source_url,
            final_url=final_url,
            fetched_at=fetched_at,
            job_title=job_title,
            company=company,
            location=location,
            work_mode=work_mode,
            job_type=job_type,
            seniority=seniority,
            salary=salary,
            role_summary=role_summary,
            core_responsibilities=core_responsibilities,
            required_qualifications=required_qualifications,
            preferred_qualifications=preferred_qualifications,
            domain_industry=domain_industry,
            functional_areas=functional_areas,
            key_signals=key_signals,
            reporting_line=self._extract_label_value(clean_text, "reports to"),
            travel_requirements=self._extract_travel_requirements(clean_text),
            benefits=benefits,
            application_deadline=structured.get("valid_through"),
            posting_date=structured.get("date_posted"),
            employment_eligibility=self._extract_keywords(
                clean_text, ["work authorization", "visa", "eligible", "employment authorization"]
            ),
            education_requirements=self._extract_keywords(clean_text, ["bachelor", "master", "mba", "degree"]),
            keywords=keywords,
            source_type="job_posting_page" if raw_html else "pasted_job_description",
            extraction_confidence=confidence,
            parse_warnings=warnings,
            missing_fields=sorted(set(missing_fields)),
            validation_status="rejected",
            rejection_reasons=[],
            dedupe_fingerprint=dedupe_fingerprint,
            raw_text_length=len(clean_text),
        )

    def _extract_structured_job_posting(self, soup: BeautifulSoup | None) -> dict[str, Any]:
        if soup is None:
            return {}
        payloads: list[dict[str, Any]] = []
        for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
            text = script.string or script.get_text()
            if not text:
                continue
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                payloads.append(parsed)
            elif isinstance(parsed, list):
                payloads.extend(item for item in parsed if isinstance(item, dict))
        for payload in payloads:
            if payload.get("@type") != "JobPosting":
                continue
            salary = payload.get("baseSalary") or {}
            value = salary.get("value") or {}
            salary_min = value.get("minValue")
            salary_max = value.get("maxValue")
            period = str(value.get("unitText", "")).lower()
            normalized_period = "year" if "year" in period else "hour" if "hour" in period else "month" if "month" in period else "unknown"
            location = ""
            location_obj = payload.get("jobLocation") or {}
            if isinstance(location_obj, list) and location_obj:
                location_obj = location_obj[0]
            address = location_obj.get("address") or {}
            location_parts = [address.get("addressLocality"), address.get("addressRegion"), address.get("addressCountry")]
            location = ", ".join([part for part in location_parts if part])
            return {
                "title": payload.get("title"),
                "company": (payload.get("hiringOrganization") or {}).get("name"),
                "location": location,
                "date_posted": payload.get("datePosted"),
                "valid_through": payload.get("validThrough"),
                "salary": SalaryInfo(
                    present=bool(salary_min or salary_max or salary),
                    currency=salary.get("currency"),
                    period=normalized_period,
                    min=float(salary_min) if salary_min is not None else None,
                    max=float(salary_max) if salary_max is not None else None,
                    raw_text=self._salary_raw_text(salary_min, salary_max, salary.get("currency"), normalized_period),
                    notes="Extracted from JSON-LD job posting metadata",
                ),
            }
        return {}

    def _salary_raw_text(self, salary_min: Any, salary_max: Any, currency: Any, period: str) -> str:
        if salary_min is None and salary_max is None:
            return ""
        return f"{currency or 'USD'} {salary_min or '?'} - {salary_max or '?'} per {period}"

    def _extract_salary(self, clean_text: str, structured: dict[str, Any]) -> SalaryInfo:
        if isinstance(structured.get("salary"), SalaryInfo) and structured["salary"].raw_text:
            return structured["salary"]

        patterns = [
            re.compile(
                r"(?P<raw>\$(?P<min>\d[\d,]{1,10})(?:\s*(?:-|—|–)\s*\$?(?P<max>\d[\d,]{1,10}))?(?:\s*(?:per|/)\s*(?P<period>year|yr|hour|hr|month))?)",
                re.IGNORECASE,
            ),
            re.compile(
                r"(?P<raw>(?P<min>\d[\d,]{1,10})\s*(?:-|—|–)\s*(?P<max>\d[\d,]{1,10})\s*USD)",
                re.IGNORECASE,
            ),
        ]
        for pattern in patterns:
            match = pattern.search(clean_text)
            if not match:
                continue
            period_text = (match.groupdict().get("period") or "").lower()
            period = "year" if period_text in {"year", "yr"} else "hour" if period_text in {"hour", "hr"} else "unknown"
            min_value = float(match.group("min").replace(",", "")) if match.groupdict().get("min") else None
            max_value = float(match.group("max").replace(",", "")) if match.groupdict().get("max") else None
            if period == "unknown" and max(min_value or 0, max_value or 0) >= 1000:
                period = "year"
            return SalaryInfo(
                present=True,
                currency="USD",
                period=period,
                min=min_value,
                max=max_value,
                raw_text=match.group("raw"),
                notes="Extracted from posting text",
            )

        qualitative_match = re.search(
            r"(?:salary|compensation)\s*(?:range)?\s*[:\-]?\s*(competitive|doe|depending on experience|market rate)",
            clean_text,
            re.IGNORECASE,
        )
        if qualitative_match:
            return SalaryInfo(
                present=True,
                currency=None,
                period="unknown",
                min=None,
                max=None,
                raw_text=qualitative_match.group(1),
                notes="Qualitative salary statement extracted from posting text",
            )
        return SalaryInfo(present=False, raw_text="", notes="Salary not confidently extracted")

    def _extract_work_mode(self, clean_text: str):
        text = clean_text.lower()
        if "hybrid" in text:
            return "hybrid"
        if "remote" in text:
            return "remote"
        if "on-site" in text or "onsite" in text or "on site" in text:
            return "onsite"
        return "unknown"

    def _extract_job_type(self, clean_text: str) -> str:
        text = clean_text.lower()
        for job_type in ["full-time", "part-time", "contract", "temporary", "internship"]:
            if job_type in text:
                return job_type
        return "unknown"

    def _extract_seniority(self, job_title: str, clean_text: str) -> str | None:
        combined = f"{job_title} {clean_text[:500]}".lower()
        for level in ["director", "senior", "lead", "manager", "principal", "staff", "vp", "head"]:
            if level in combined:
                return level
        return None

    def _extract_role_summary(self, clean_text: str) -> str:
        paragraphs = [block.strip() for block in clean_text.split("\n\n") if block.strip()]
        for paragraph in paragraphs:
            if len(paragraph) >= 120:
                return paragraph[:800]
        lines = [line.strip() for line in clean_text.splitlines() if line.strip()]
        joined = " ".join(lines[:8])
        return joined[:800]

    def _extract_label_value(self, clean_text: str, label: str) -> str:
        pattern = re.compile(rf"{re.escape(label)}\s*[:\-]\s*(.+)", re.IGNORECASE)
        for line in clean_text.splitlines():
            match = pattern.search(line)
            if match:
                return match.group(1).strip()
        return ""

    def _extract_company_from_title(self, title: str) -> str:
        if " at " in title.lower():
            return title.split(" at ", 1)[1].strip()
        if "|" in title:
            return title.split("|")[-1].strip()
        return ""

    def _extract_location(self, clean_text: str) -> str:
        patterns = [
            re.compile(r"location\s*[:\-]\s*(.+)", re.IGNORECASE),
            re.compile(r"\b(remote|hybrid|onsite)\b[, ]+([A-Z][A-Za-z\s]+,\s*[A-Z]{2})"),
        ]
        for pattern in patterns:
            match = pattern.search(clean_text)
            if not match:
                continue
            return match.group(match.lastindex or 1).strip()
        return ""

    def _extract_travel_requirements(self, clean_text: str) -> str | None:
        match = re.search(r"travel[^.\n]*?(?:\d+%|occasionally|frequently|as needed)", clean_text, re.IGNORECASE)
        return match.group(0).strip() if match else None

    def _extract_section_items(self, clean_text: str, section_key: str) -> list[str]:
        labels = SECTION_LABELS[section_key]
        lower_lines = clean_text.splitlines()
        collected: list[str] = []
        for index, line in enumerate(lower_lines):
            normalized_line = self._normalize_line_for_matching(line)
            if not any(label in normalized_line for label in labels):
                continue
            for candidate in lower_lines[index + 1 : index + 16]:
                item = candidate.strip(" -*	")
                candidate_lower = self._normalize_line_for_matching(item)
                if not item:
                    continue
                if any(label in candidate_lower for label in labels):
                    continue
                if self._looks_like_section_header(candidate):
                    if collected:
                        break
                    continue
                if len(item) < 12:
                    continue
                collected.append(item)
            if collected:
                break
        if collected:
            return self._dedupe_preserve_order(collected)

        fallback = []
        for line in lower_lines:
            item = line.strip(" -*	")
            normalized_item = self._normalize_line_for_matching(item)
            if len(item) >= 20 and any(token in normalized_item for token in labels):
                fallback.append(item)
        return self._dedupe_preserve_order(fallback[:6])

    def _normalize_line_for_matching(self, value: str) -> str:
        lowered = value.lower().strip()
        replacements = {
            "â": "'",
            "’": "'",
            "â": "-",
            "â": "-",
            "Â": "",
        }
        for bad, good in replacements.items():
            lowered = lowered.replace(bad.lower(), good)
        return lowered.rstrip(":")

    def _looks_like_section_header(self, value: str) -> bool:
        stripped = value.strip()
        if not stripped:
            return False
        lowered = self._normalize_line_for_matching(stripped)
        if stripped.endswith(":"):
            return True
        common_headers = {
            "job type",
            "location",
            "salary",
            "ref. no",
            "travel requirements",
            "benefits",
            "apply now",
        }
        if lowered in common_headers:
            return True
        if len(stripped.split()) <= 4 and len(stripped) < 40 and stripped == stripped.title() and stripped.isascii():
            return True
        return False

    def _extract_keywords(self, clean_text: str, candidates: list[str]) -> list[str]:
        text = clean_text.lower()
        return [candidate for candidate in candidates if candidate in text]

    def _extract_top_keywords(self, clean_text: str) -> list[str]:
        candidates = [
            "sales",
            "revenue",
            "marketing",
            "operations",
            "leadership",
            "strategy",
            "analytics",
            "forecasting",
            "stakeholder management",
            "cross-functional",
            "pipeline",
            "gtm",
        ]
        return self._extract_keywords(clean_text, candidates)

    def _guess_job_title_from_text(self, clean_text: str) -> str:
        for line in clean_text.splitlines()[:8]:
            if 4 <= len(line.split()) <= 12 and len(line) < 100:
                if any(token in line.lower() for token in ["manager", "director", "engineer", "marketing", "sales", "operations", "analyst"]):
                    return line.strip()
        return ""

    def _meta_content(self, soup: BeautifulSoup | None, property_name: str) -> str:
        if soup is None:
            return ""
        tag = soup.find("meta", attrs={"property": property_name})
        if tag and tag.get("content"):
            return str(tag["content"]).strip()
        return ""

    def _estimate_confidence(
        self,
        *,
        clean_text: str,
        job_title: str,
        company: str,
        location: str,
        work_mode: str,
        role_summary: str,
        responsibilities: list[str],
        required_qualifications: list[str],
        salary: SalaryInfo,
    ) -> tuple[float, list[str]]:
        score = 0.2
        warnings: list[str] = []
        if len(clean_text) >= 1500:
            score += 0.15
        else:
            warnings.append("Extracted text is shorter than recommended minimum")
        if job_title:
            score += 0.1
        else:
            warnings.append("Job title could not be confidently extracted")
        if company:
            score += 0.1
        else:
            warnings.append("Company could not be confidently extracted")
        if location:
            score += 0.1
        else:
            warnings.append("Location could not be confidently extracted")
        if work_mode != "unknown":
            score += 0.1
        else:
            warnings.append("Work mode is unknown")
        if salary.present and salary.raw_text:
            score += 0.15
        else:
            warnings.append("Salary was not confidently extracted")
        if len(role_summary) >= 80:
            score += 0.1
        if len(responsibilities) >= 3:
            score += 0.05
        else:
            warnings.append("Responsibilities section is sparse")
        if len(required_qualifications) >= 2:
            score += 0.05
        else:
            warnings.append("Required qualifications section is sparse")
        return round(min(score, 0.99), 2), warnings

    def _first_non_blank(self, *values: str | None) -> str:
        for value in values:
            if value and value.strip():
                return value.strip()
        return ""

    def _dedupe_preserve_order(self, values: list[str]) -> list[str]:
        output: list[str] = []
        seen: set[str] = set()
        for value in values:
            normalized = value.lower()
            if normalized in seen:
                continue
            seen.add(normalized)
            output.append(value)
        return output
