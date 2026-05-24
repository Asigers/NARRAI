"""Core data contracts shared across all pipeline stages.

Rule: nothing crosses a stage boundary except instances of these models.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------


class Language(str, Enum):
    EN = "en"
    ZH = "zh"


class TopicBrief(BaseModel):
    """User-facing input. Stage 0."""

    model_config = ConfigDict(extra="forbid")

    topic: str = Field(min_length=4, max_length=240)
    duration_sec: int = Field(default=60, ge=20, le=120)
    language: Language = Language.EN
    style: str = Field(
        default="concise, factual, energetic narration for short-form social video",
        max_length=400,
    )
    audience: str = Field(default="general curious adult", max_length=200)


# ---------------------------------------------------------------------------
# Stage 1: Script
# ---------------------------------------------------------------------------


class ScriptScene(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0)
    narration: str = Field(min_length=4, max_length=600)
    visual_intent: str = Field(min_length=4, max_length=400)
    keywords: list[str] = Field(default_factory=list, max_length=8)
    on_screen_text: str | None = Field(default=None, max_length=80)


class ScriptDraft(BaseModel):
    """Stage 1 output. Single source of truth for narration content."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=3, max_length=120)
    hook: str = Field(min_length=3, max_length=240)
    scenes: list[ScriptScene] = Field(min_length=3, max_length=12)
    cta: str | None = Field(default=None, max_length=160)
    language: Language

    @field_validator("scenes")
    @classmethod
    def _scene_indices_contiguous(cls, scenes: list[ScriptScene]) -> list[ScriptScene]:
        for expected, scene in enumerate(scenes):
            if scene.index != expected:
                raise ValueError(f"scene index {scene.index} out of order; expected {expected}")
        return scenes

    @property
    def full_narration(self) -> str:
        return " ".join(s.narration.strip() for s in self.scenes)


# ---------------------------------------------------------------------------
# Stage 2: Voice
# ---------------------------------------------------------------------------


class WordTiming(BaseModel):
    model_config = ConfigDict(extra="forbid")

    word: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)


class VoiceClip(BaseModel):
    """One TTS clip, scoped to a single scene."""

    model_config = ConfigDict(extra="forbid")

    scene_index: int = Field(ge=0)
    audio_path: str
    duration_ms: int = Field(ge=0)
    words: list[WordTiming] = Field(default_factory=list)
    voice_id: str
    sample_rate: int = Field(default=24000)


class VoiceTrack(BaseModel):
    """Stage 2 output. One TTS clip per scene."""

    model_config = ConfigDict(extra="forbid")

    clips: list[VoiceClip]
    total_duration_ms: int = Field(ge=0)


# ---------------------------------------------------------------------------
# Stage 3: Captions (derived from script + voice timestamps)
# ---------------------------------------------------------------------------


class CaptionCue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_index: int = Field(ge=0)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=120)


class CaptionTrack(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cues: list[CaptionCue]
    language: Language


# ---------------------------------------------------------------------------
# Stage 4: Assets / visual plan
# ---------------------------------------------------------------------------


class AssetKind(str, Enum):
    STOCK_VIDEO = "stock_video"
    STOCK_IMAGE = "stock_image"
    AI_IMAGE = "ai_image"
    AI_VIDEO = "ai_video"
    SOLID_COLOR = "solid_color"  # safe fallback


class SceneAsset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_index: int = Field(ge=0)
    kind: AssetKind
    path: str  # local file path or placeholder spec for solid_color
    source: str = Field(default="local", max_length=80)  # provider/source name
    attribution: str | None = None
    width: int | None = None
    height: int | None = None


class AssetPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    assets: list[SceneAsset]


# ---------------------------------------------------------------------------
# Stage 5: Timeline (single source of truth for rendering)
# ---------------------------------------------------------------------------


class AspectRatio(str, Enum):
    VERTICAL_9_16 = "9:16"
    HORIZONTAL_16_9 = "16:9"


class TimelineShot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scene_index: int = Field(ge=0)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    asset: SceneAsset
    voice: VoiceClip
    captions: list[CaptionCue]

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


class Timeline(BaseModel):
    """Stage 5 output. Drives renderer for every aspect ratio."""

    model_config = ConfigDict(extra="forbid")

    shots: list[TimelineShot]
    total_duration_ms: int = Field(ge=0)
    language: Language

    @field_validator("shots")
    @classmethod
    def _shots_non_empty(cls, shots: list[TimelineShot]) -> list[TimelineShot]:
        if not shots:
            raise ValueError("timeline must contain at least one shot")
        return shots


# ---------------------------------------------------------------------------
# Stage 6: Render outputs
# ---------------------------------------------------------------------------


class RenderOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    aspect: AspectRatio
    path: str
    width: int
    height: int
    duration_ms: int


# ---------------------------------------------------------------------------
# Job envelope (persisted)
# ---------------------------------------------------------------------------


class JobStatus(str, Enum):
    PENDING = "pending"
    SCRIPTING = "scripting"
    VOICING = "voicing"
    CAPTIONING = "captioning"
    ASSETS = "assets"
    RENDERING = "rendering"
    DONE = "done"
    FAILED = "failed"


class JobRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str = Field(default_factory=lambda: uuid4().hex[:12])
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    status: JobStatus = JobStatus.PENDING
    brief: TopicBrief

    script: ScriptDraft | None = None
    voice: VoiceTrack | None = None
    captions: CaptionTrack | None = None
    assets: AssetPlan | None = None
    timeline: Timeline | None = None
    renders: list[RenderOutput] = Field(default_factory=list)

    error: str | None = None
