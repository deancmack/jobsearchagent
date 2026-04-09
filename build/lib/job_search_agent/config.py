from __future__ import annotations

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

    @classmethod
    def from_project_root(cls, project_root: Path) -> "Settings":
        return cls(
            project_root=project_root,
            data_dir=project_root / "data",
            profiles_dir=project_root / "profiles",
        )
