from __future__ import annotations

import unittest
from datetime import datetime, UTC
from pathlib import Path

from job_search_agent.config import Settings
from job_search_agent.graph import PipelineRunner, build_graph
from job_search_agent.ingestion import load_pasted_jobs_from_dir, parse_pasted_job_blob, split_pasted_job_blob
from job_search_agent.main import build_arg_parser
from job_search_agent.normalization import JobNormalizer
from job_search_agent.renderer import render_normalized_txt
from job_search_agent.rlm_adapter import RLMAdapter
from job_search_agent.schemas import AnalysisResult, NormalizedJob, RunManifest, SalaryInfo
from job_search_agent.storage import StorageManager
from job_search_agent.validation import FETCH_FALLBACK_GUIDANCE, validate_job


VALID_PASTED_JD = """Senior Revenue Operations Manager
Company: Example Corp
Location: New York, NY
Remote
Salary: $190,000 - $220,000 per year

This role leads revenue operations planning, forecasting, and cross-functional execution for the go-to-market organization. The person will own operating rhythms, drive inspection, and help leadership make better decisions across sales, marketing, and customer success. The role partners deeply with finance and product leadership to improve execution quality and strategic planning. This role leads revenue operations planning, forecasting, and cross-functional execution for the go-to-market organization. The person will own operating rhythms, drive inspection, and help leadership make better decisions across sales, marketing, and customer success. The role partners deeply with finance and product leadership to improve execution quality and strategic planning. This role leads revenue operations planning, forecasting, and cross-functional execution for the go-to-market organization. The person will own operating rhythms, drive inspection, and help leadership make better decisions across sales, marketing, and customer success. The role partners deeply with finance and product leadership to improve execution quality and strategic planning.

Responsibilities:
Lead forecasting cadence across GTM teams
Own pipeline quality and inspection routines
Partner with finance and sales leadership on operating plans

Requirements:
8+ years in revenue operations or GTM strategy
Strong stakeholder management and analytical skill
Experience building forecasting and operating cadences
"""


def make_job(**overrides) -> NormalizedJob:
    payload = {
        "job_id": "job-123",
        "run_id": "run-123",
        "source_url": "https://example.com/job",
        "final_url": "https://example.com/job",
        "fetched_at": datetime.now(UTC),
        "job_title": "Senior Revenue Operations Manager",
        "company": "Example Corp",
        "location": "New York, NY",
        "work_mode": "remote",
        "job_type": "full-time",
        "seniority": "senior",
        "salary": SalaryInfo(
            present=True,
            currency="USD",
            period="year",
            min=170000,
            max=210000,
            raw_text="$170,000 - $210,000",
            notes="Base salary range stated explicitly",
        ),
        "role_summary": "This role leads revenue operations planning, cross-functional execution, and forecasting for a growth-stage SaaS company. " * 2,
        "core_responsibilities": [
            "Lead forecasting cadence across GTM teams",
            "Own pipeline quality and inspection routines",
            "Partner with finance and sales leadership on operating plans",
        ],
        "required_qualifications": [
            "8+ years in revenue operations or GTM strategy",
            "Strong stakeholder management and analytical skill",
        ],
        "preferred_qualifications": ["Experience in B2B SaaS"],
        "domain_industry": ["saas"],
        "functional_areas": ["operations", "revenue"],
        "key_signals": ["leadership", "strategy"],
        "reporting_line": "VP of Revenue",
        "travel_requirements": "Occasional travel up to 20%",
        "benefits": ["Medical", "401k"],
        "application_deadline": None,
        "posting_date": None,
        "employment_eligibility": ["Authorized to work in the US"],
        "education_requirements": ["Bachelor degree"],
        "keywords": ["revenue", "operations", "forecasting"],
        "source_type": "job_posting_page",
        "extraction_confidence": 0.88,
        "parse_warnings": [],
        "missing_fields": [],
        "validation_status": "rejected",
        "rejection_reasons": [],
        "dedupe_fingerprint": "abc123",
        "raw_text_length": 2200,
    }
    payload.update(overrides)
    return NormalizedJob(**payload)


class RecordingAdapter(RLMAdapter):
    def __init__(self) -> None:
        self.calls: list[str] = []

    def analyze(
        self,
        *,
        job_id: str,
        normalized_job_txt: str,
        candidate_profile_bundle: str,
        strategy_notes: str | None = None,
        user_preferences: str | None = None,
    ) -> AnalysisResult:
        self.calls.append(job_id)
        return AnalysisResult(
            job_id=job_id,
            fit_score=0.8,
            interview_probability=70,
            offer_probability_if_interviewed=50,
            compensation_trajectory=7,
            strategic_career_value=8,
            background_fit=7,
            mismatch_severity=2,
            strengths=["Aligned"],
            risks=["Stub"],
            framing_recommendations=["Lead with results"],
            apply_recommendation="apply_now",
            narrative_summary="Aligned role",
            confidence=0.7,
        )


class ValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = Settings.from_project_root(Path("."))

    def test_rejects_when_salary_missing(self) -> None:
        job = make_job(salary=SalaryInfo(present=False, raw_text=""))
        validated = validate_job(job, self.settings)
        self.assertEqual(validated.validation_status, "rejected")
        self.assertIn("salary missing", validated.rejection_reasons)

    def test_rejects_when_confidence_too_low(self) -> None:
        job = make_job(extraction_confidence=0.4)
        validated = validate_job(job, self.settings)
        self.assertEqual(validated.validation_status, "rejected")
        self.assertIn("extraction_confidence below threshold", validated.rejection_reasons)

    def test_rejects_when_work_mode_unknown(self) -> None:
        job = make_job(work_mode="unknown")
        validated = validate_job(job, self.settings)
        self.assertEqual(validated.validation_status, "rejected")
        self.assertIn("work_mode unknown", validated.rejection_reasons)

    def test_rejects_when_sections_too_sparse(self) -> None:
        job = make_job(core_responsibilities=["One item"], required_qualifications=["One item"])
        validated = validate_job(job, self.settings)
        self.assertEqual(validated.validation_status, "rejected")
        self.assertIn("core_responsibilities has fewer than 3 items", validated.rejection_reasons)
        self.assertIn("required_qualifications has fewer than 2 items", validated.rejection_reasons)

    def test_fetch_failure_adds_fallback_guidance(self) -> None:
        job = make_job(
            rejection_reasons=["fetch failed"],
            job_title="",
            company="",
            location="",
            work_mode="unknown",
            salary=SalaryInfo(present=False, raw_text=""),
            role_summary="",
            core_responsibilities=[],
            required_qualifications=[],
            extraction_confidence=0.0,
            raw_text_length=0,
        )
        validated = validate_job(job, self.settings)
        self.assertIn("fetch failed", validated.rejection_reasons)
        self.assertIn(FETCH_FALLBACK_GUIDANCE, validated.rejection_reasons)

    def test_accepted_jobs_render_txt(self) -> None:
        job = validate_job(make_job(), self.settings)
        self.assertEqual(job.validation_status, "accepted")
        rendered = render_normalized_txt(job)
        self.assertIn("JOB TITLE: Senior Revenue Operations Manager", rendered)
        self.assertIn("SALARY:", rendered)


class AnalysisGuardrailTests(unittest.TestCase):
    def test_rejected_jobs_do_not_proceed_to_analysis(self) -> None:
        tmp_path = Path(self.id().replace(".", "_"))
        tmp_path.mkdir(exist_ok=True)
        settings = Settings.from_project_root(tmp_path)
        storage = StorageManager(tmp_path)
        adapter = RecordingAdapter()
        runner = PipelineRunner(settings=settings, storage=storage, adapter=adapter)
        accepted = validate_job(make_job(job_id="accepted-job"), settings)
        rejected = validate_job(make_job(job_id="rejected-job", work_mode="unknown"), settings)
        state = {
            "run_id": "run-123",
            "run_manifest": RunManifest(
                run_id="run-123",
                input_urls=[],
                accepted_job_ids=["accepted-job"],
                rejected_job_ids=["rejected-job"],
                started_at=datetime.now(UTC),
            ),
            "normalized_jobs": {"accepted-job": accepted, "rejected-job": rejected},
            "normalized_txt": {"accepted-job": render_normalized_txt(accepted)},
            "analyses": {},
            "candidate_profile_bundle": "revenue operations leadership",
        }
        output = runner.run_rlm_fit_analysis(state)
        self.assertIn("accepted-job", output["analyses"])
        self.assertNotIn("rejected-job", output["analyses"])
        self.assertEqual(adapter.calls, ["accepted-job"])


class PastedInputTests(unittest.TestCase):
    def test_load_pasted_jobs_supports_optional_source_url_header(self) -> None:
        tmp_path = Path(self.id().replace(".", "_"))
        tmp_path.mkdir(exist_ok=True)
        pasted_path = tmp_path / "sample.md"
        pasted_path.write_text(
            "Source URL: https://example.com/jobs/123\n\nSenior Revenue Operations Manager\nSalary: $190,000 - $220,000\n",
            encoding="utf-8",
        )

        jobs = load_pasted_jobs_from_dir(tmp_path)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source_url, "https://example.com/jobs/123")
        self.assertNotIn("Source URL:", jobs[0].content)

    def test_ingest_inputs_preloads_pasted_files_without_fetching(self) -> None:
        tmp_path = Path(self.id().replace(".", "_"))
        project_root = tmp_path / "project"
        pasted_dir = project_root / "pasted"
        profiles_dir = project_root / "profiles"
        pasted_dir.mkdir(parents=True, exist_ok=True)
        profiles_dir.mkdir(parents=True, exist_ok=True)
        (profiles_dir / "candidate.txt").write_text("revenue operations leadership", encoding="utf-8")
        (pasted_dir / "job.txt").write_text(
            "Senior Revenue Operations Manager\nLocation: New York, NY\nSalary: $190,000 - $220,000\n",
            encoding="utf-8",
        )

        settings = Settings.from_project_root(project_root)
        storage = StorageManager(project_root)
        runner = PipelineRunner(settings=settings, storage=storage, adapter=RecordingAdapter())

        output = runner.ingest_inputs({"pasted_dir": str(pasted_dir), "profile_dir": str(profiles_dir)})

        self.assertEqual(len(output["job_states"]), 1)
        runtime = next(iter(output["job_states"].values()))
        self.assertEqual(runtime.input_kind, "pasted")
        self.assertEqual(runtime.status, "extracted")
        self.assertTrue(runtime.clean_text_path)
        self.assertEqual(next(iter(output["fetch_metadata"].values())).fetch_method, "pasted_text_file")
        self.assertEqual(len(output["raw_html"]), 0)
        self.assertEqual(len(output["clean_text"]), 1)

    def test_split_pasted_job_blob_uses_literal_marker(self) -> None:
        blob = "First JD\nNext Job Description\nSecond JD\nNext Job Description\nThird JD"
        parts = split_pasted_job_blob(blob)
        self.assertEqual(parts, ["First JD", "Second JD", "Third JD"])

    def test_parse_pasted_job_blob_supports_source_headers(self) -> None:
        tmp_path = Path(self.id().replace(".", "_"))
        tmp_path.mkdir(exist_ok=True)
        pasted_blob = tmp_path / "blob.txt"
        pasted_blob.write_text(
            "Source URL: https://example.com/1\n\nFirst JD\nNext Job Description\nSecond JD",
            encoding="utf-8",
        )
        jobs = parse_pasted_job_blob(pasted_blob)
        self.assertEqual(jobs[0][0], "https://example.com/1")
        self.assertEqual(jobs[0][1], "First JD")
        self.assertEqual(jobs[1][1], "Second JD")


class ContinuationWorkflowTests(unittest.TestCase):
    def test_continuation_run_carries_forward_accepted_jobs_and_adds_blob_jobs(self) -> None:
        tmp_path = Path(self.id().replace(".", "_"))
        project_root = tmp_path / "project"
        profiles_dir = project_root / "profiles"
        inputs_dir = project_root / "inputs"
        profiles_dir.mkdir(parents=True, exist_ok=True)
        inputs_dir.mkdir(parents=True, exist_ok=True)
        (profiles_dir / "candidate.txt").write_text("revenue operations leadership forecasting strategy", encoding="utf-8")

        settings = Settings.from_project_root(project_root)
        storage = StorageManager(project_root)
        adapter = RecordingAdapter()
        runner = PipelineRunner(settings=settings, storage=storage, adapter=adapter)
        graph = build_graph(runner)

        prior_job = validate_job(make_job(job_id="accepted-existing", run_id="run_old"), settings)
        prior_clean = storage.write_text("clean_text", "run_old_accepted-existing.txt", VALID_PASTED_JD)
        prior_normalized = storage.write_json("normalized_json", "run_old_accepted-existing.json", prior_job)
        prior_analysis = storage.write_json(
            "analysis",
            "run_old_accepted-existing.json",
            adapter.analyze(
                job_id="accepted-existing",
                normalized_job_txt=render_normalized_txt(prior_job),
                candidate_profile_bundle="revenue operations leadership forecasting strategy",
            ),
        )
        prior_manifest = RunManifest(
            run_id="run_old",
            input_urls=[prior_job.source_url, "https://example.com/rejected"],
            accepted_job_ids=["accepted-existing"],
            rejected_job_ids=["rejected-old"],
            started_at=datetime.now(UTC),
            report_paths=[str(project_root / "data" / "reports" / "run_old.md")],
        )
        storage.write_json("manifests", "run_old.json", prior_manifest)
        storage.write_json(
            "state",
            "run_old.json",
            {
                "run_id": "run_old",
                "job_states": {
                    "accepted-existing": {
                        "job_id": "accepted-existing",
                        "url": prior_job.source_url,
                        "status": "analyzed",
                        "input_kind": "url",
                        "clean_text_path": str(prior_clean),
                        "normalized_json_path": str(prior_normalized),
                        "analysis_path": str(prior_analysis),
                        "rejection_reasons": [],
                        "errors": [],
                    }
                },
            },
        )

        pasted_blob = inputs_dir / "continuation_blob.txt"
        pasted_blob.write_text(
            VALID_PASTED_JD + "\nNext Job Description\n" + VALID_PASTED_JD.replace("Example Corp", "Second Corp"),
            encoding="utf-8",
        )

        result = graph.invoke(
            {
                "profile_dir": str(profiles_dir),
                "continue_run": "run_old",
                "pasted_file": str(pasted_blob),
            }
        )

        self.assertTrue(result["run_id"].startswith("run_old__cont_"))
        self.assertGreaterEqual(len(result["run_manifest"].accepted_job_ids), 3)
        self.assertEqual(len(result["run_manifest"].rejected_job_ids), 0)
        self.assertIn("accepted-existing", result["run_manifest"].accepted_job_ids)
        self.assertEqual(len(result["analyses"]), 3)
        self.assertEqual(len(adapter.calls), 4)
        continuation_dir = project_root / "data" / "inputs" / "continuations" / result["run_id"]
        self.assertTrue(continuation_dir.exists())
        self.assertEqual(len(list(continuation_dir.glob("*.txt"))), 2)


class CliTests(unittest.TestCase):
    def test_parser_accepts_pasted_dir(self) -> None:
        parser = build_arg_parser()
        args = parser.parse_args(["--pasted-dir", "data/pasted", "--profile-dir", "profiles"])
        self.assertEqual(args.pasted_dir, "data/pasted")
        self.assertIsNone(args.input_file)

    def test_parser_accepts_continue_run_with_pasted_file(self) -> None:
        parser = build_arg_parser()
        args = parser.parse_args(["--continue-run", "run_123", "--pasted-file", "blob.txt", "--profile-dir", "profiles"])
        self.assertEqual(args.continue_run, "run_123")
        self.assertEqual(args.pasted_file, "blob.txt")


class NormalizationBehaviorTests(unittest.TestCase):
    def test_extracts_you_will_and_you_have_sections(self) -> None:
        normalizer = JobNormalizer()
        clean_text = """
Real Estate & Transaction Manager
Waymo
Location: New York City, New York, US
You will:
Work collaboratively with internal stakeholders to advance real estate projects to deliver critical infrastructure supporting the operations business
Develop market and site-level execution strategies based on company goals and product nuances
Problem-solve complex transactional and project challenges to ensure timely and budget-compliant infrastructure delivery
You have:
A minimum of 7 years of experience in commercial real estate
Highly proficient real estate acumen, including complex lease transactions, financial analysis, and portfolio management
Experience working cross functionally to deliver a holistic project
Salary Range
$190,000—$241,000 USD
"""
        responsibilities = normalizer._extract_section_items(clean_text, "core_responsibilities")
        required = normalizer._extract_section_items(clean_text, "required_qualifications")
        self.assertGreaterEqual(len(responsibilities), 3)
        self.assertGreaterEqual(len(required), 2)

    def test_extracts_qualitative_salary(self) -> None:
        normalizer = JobNormalizer()
        salary = normalizer._extract_salary("salary\nCompetitive", {})
        self.assertTrue(salary.present)
        self.assertEqual(salary.raw_text.lower(), "competitive")


if __name__ == "__main__":
    unittest.main()
