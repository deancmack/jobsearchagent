from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel


class StorageManager:
    def __init__(self, project_root: Path) -> None:
        self.project_root = project_root
        self.data_dir = project_root / "data"
        self.paths = {
            "inputs": self.data_dir / "inputs",
            "raw_html": self.data_dir / "raw_html",
            "clean_text": self.data_dir / "clean_text",
            "normalized_json": self.data_dir / "normalized_json",
            "normalized_txt": self.data_dir / "normalized_txt",
            "analysis": self.data_dir / "analysis",
            "reports": self.data_dir / "reports",
            "state": self.data_dir / "state",
            "manifests": self.data_dir / "manifests",
        }
        for path in self.paths.values():
            path.mkdir(parents=True, exist_ok=True)

    def write_text(self, category: str, filename: str, content: str) -> Path:
        path = self.paths[category] / filename
        path.write_text(content, encoding="utf-8")
        return path

    def write_json(self, category: str, filename: str, payload: dict[str, Any] | BaseModel) -> Path:
        path = self.paths[category] / filename
        data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else payload
        path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
        return path
