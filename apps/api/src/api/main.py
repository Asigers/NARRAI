"""FastAPI HTTP layer."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi import FastAPI, HTTPException

from ..domain.models import AspectRatio, JobRecord, TopicBrief
from ..storage import JobStore
from ..workflows import VideoGenerationWorkflow

app = FastAPI(title="AI Video MVP")
_store = JobStore()
_workflow = VideoGenerationWorkflow(store=_store)
_pool = ThreadPoolExecutor(max_workers=2)


@app.post("/jobs", response_model=JobRecord)
def create_job(brief: TopicBrief) -> JobRecord:
    job = _workflow.submit(brief)
    _pool.submit(_safe_run, job.job_id)
    return job


@app.get("/jobs/{job_id}", response_model=JobRecord)
def get_job(job_id: str) -> JobRecord:
    try:
        return _store.load(job_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.post("/jobs/{job_id}/rerun", response_model=JobRecord)
def rerun(job_id: str) -> JobRecord:
    _pool.submit(_safe_run, job_id)
    return _store.load(job_id)


def _safe_run(job_id: str) -> None:
    try:
        _workflow.run(
            job_id,
            aspects=[AspectRatio.VERTICAL_9_16, AspectRatio.HORIZONTAL_16_9],
        )
    except Exception:  # noqa: BLE001
        # Already persisted to job record by workflow.
        pass
