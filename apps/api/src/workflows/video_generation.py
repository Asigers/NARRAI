"""End-to-end orchestration.

This is an in-process async pipeline today. Every stage:
  - takes typed input,
  - returns typed output,
  - persists its result so a re-run can skip already-done stages.

Designed so each `_run_*` step maps 1:1 to a Temporal activity later.
"""

from __future__ import annotations

from pathlib import Path

from ..config import get_settings
from ..domain.models import (
    AspectRatio,
    JobRecord,
    JobStatus,
    TopicBrief,
)
from ..render import FFmpegRenderer, TimelineBuilder
from ..services.asset_pipeline import AssetPipeline
from ..services.caption_aligner import CaptionAligner
from ..services.script_pipeline import ScriptPipeline
from ..services.voice_pipeline import VoicePipeline
from ..storage import JobStore


class VideoGenerationWorkflow:
    def __init__(self, store: JobStore | None = None) -> None:
        self.store = store or JobStore()
        self.settings = get_settings()
        self.script = ScriptPipeline()
        self.voice = VoicePipeline()
        self.captions = CaptionAligner()
        self.assets = AssetPipeline()
        self.timeline = TimelineBuilder()
        self.renderer = FFmpegRenderer()

    # ------------------------------------------------------------------
    def submit(self, brief: TopicBrief) -> JobRecord:
        job = JobRecord(brief=brief)
        return self.store.save(job)

    def run(self, job_id: str, *, aspects: list[AspectRatio] | None = None) -> JobRecord:
        aspects = aspects or [AspectRatio.VERTICAL_9_16, AspectRatio.HORIZONTAL_16_9]
        job = self.store.load(job_id)
        try:
            job = self._run_script(job)
            job = self._run_voice(job)
            job = self._run_captions(job)
            job = self._run_assets(job)
            job = self._run_timeline(job)
            job = self._run_render(job, aspects)
            job.status = JobStatus.DONE
            job.error = None
            self.store.save(job)
        except Exception as e:  # noqa: BLE001
            job.status = JobStatus.FAILED
            job.error = f"{type(e).__name__}: {e}"
            self.store.save(job)
            raise
        return job

    # ------------------------------------------------------------------
    def _job_dir(self, job_id: str) -> Path:
        return self.settings.job_dir(job_id)

    def _run_script(self, job: JobRecord) -> JobRecord:
        if job.script:
            return job
        job.status = JobStatus.SCRIPTING
        self.store.save(job)
        job.script = self.script.run(job.brief)
        self.store.write_artifact(job.job_id, "script.json", job.script.model_dump())
        return self.store.save(job)

    def _run_voice(self, job: JobRecord) -> JobRecord:
        if job.voice:
            return job
        assert job.script
        job.status = JobStatus.VOICING
        self.store.save(job)
        out_dir = self._job_dir(job.job_id) / "voice"
        out_dir.mkdir(parents=True, exist_ok=True)
        job.voice = self.voice.run(job.script, out_dir)
        self.store.write_artifact(job.job_id, "voice.json", job.voice.model_dump())
        return self.store.save(job)

    def _run_captions(self, job: JobRecord) -> JobRecord:
        if job.captions:
            return job
        assert job.script and job.voice
        job.status = JobStatus.CAPTIONING
        self.store.save(job)
        job.captions = self.captions.run(job.script, job.voice)
        self.store.write_artifact(job.job_id, "captions.json", job.captions.model_dump())
        return self.store.save(job)

    def _run_assets(self, job: JobRecord) -> JobRecord:
        if job.assets:
            return job
        assert job.script
        job.status = JobStatus.ASSETS
        self.store.save(job)
        out_dir = self._job_dir(job.job_id) / "assets"
        job.assets = self.assets.run(job.script, out_dir)
        self.store.write_artifact(job.job_id, "assets.json", job.assets.model_dump())
        return self.store.save(job)

    def _run_timeline(self, job: JobRecord) -> JobRecord:
        if job.timeline:
            return job
        assert job.script and job.voice and job.captions and job.assets
        job.timeline = self.timeline.build(
            script=job.script,
            voice=job.voice,
            captions=job.captions,
            assets=job.assets,
        )
        self.store.write_artifact(job.job_id, "timeline.json", job.timeline.model_dump())
        return self.store.save(job)

    def _run_render(self, job: JobRecord, aspects: list[AspectRatio]) -> JobRecord:
        assert job.timeline
        job.status = JobStatus.RENDERING
        self.store.save(job)
        work = self._job_dir(job.job_id) / "render"
        work.mkdir(parents=True, exist_ok=True)
        outs = []
        for aspect in aspects:
            outs.append(self.renderer.render(timeline=job.timeline, aspect=aspect, work_dir=work))
        job.renders = outs
        return self.store.save(job)
