from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class Settings:
    project_root: Path
    data_dir: Path
    profiles_dir: Path
    request_timeout_seconds: int = 20
    minimum_confidence: float = 0.75
    minimum_raw_text_length: int = 1500
    minimum_role_summary_length: int = 80
    supabase_url: str | None = None
    supabase_key: str | None = None
    use_supabase_rlm_workflow: bool = False

    @classmethod
    def from_project_root(cls, project_root: Path) -> "Settings":
        supabase_url = os.getenv("SUPABASE_URL")
        supabase_key = os.getenv("SUPABASE_KEY")
        use_supabase_rlm_workflow = os.getenv("USE_SUPABASE_RLM_WORKFLOW", "false").lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        return cls(
            project_root=project_root,
            data_dir=project_root / "data",
            profiles_dir=project_root / "profiles",
            supabase_url=supabase_url,
            supabase_key=supabase_key,
            use_supabase_rlm_workflow=use_supabase_rlm_workflow,
        )

    @property
    def has_supabase(self) -> bool:
        return bool(self.supabase_url and self.supabase_key)
