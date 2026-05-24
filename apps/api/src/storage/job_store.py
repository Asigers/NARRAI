"""Local filesystem job persistence. Designed so every stage output survives a crash."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from ..config import get_settings
from ..domain.models import JobRecord


class JobStore:
    def __init__(self, root: Path | None = None) -> None:
        settings = get_settings()
        self.root = root or (settings.workspace_dir / "jobs")
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, job_id: str) -> Path:
        return self.root / job_id / "job.json"

    def save(self, job: JobRecord) -> JobRecord:
        job.updated_at = datetime.utcnow()
        path = self._path(job.job_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(job.model_dump_json(indent=2))
        return job

    def load(self, job_id: str) -> JobRecord:
        path = self._path(job_id)
        if not path.exists():
            raise FileNotFoundError(f"job {job_id} not found")
        return JobRecord.model_validate_json(path.read_text())

    def list_ids(self) -> list[str]:
        return sorted(p.name for p in self.root.iterdir() if (p / "job.json").exists())

    def write_artifact(self, job_id: str, name: str, payload: dict | str | bytes) -> Path:
        d = self.root / job_id
        d.mkdir(parents=True, exist_ok=True)
        path = d / name
        if isinstance(payload, (dict, list)):
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
        elif isinstance(payload, str):
            path.write_text(payload)
        else:
            path.write_bytes(payload)
        return path
