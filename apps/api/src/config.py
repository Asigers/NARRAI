"""Runtime configuration loaded from environment / .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LLM
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"

    # TTS
    tts_provider: str = "edge"  # edge | openai
    tts_voice_zh: str = "zh-CN-YunxiNeural"
    tts_voice_en: str = "en-US-AriaNeural"

    # Assets
    pexels_api_key: str = ""

    # Storage
    workspace_dir: Path = Field(default=Path(".workspace"))

    # Render
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"

    def job_dir(self, job_id: str) -> Path:
        d = self.workspace_dir / "jobs" / job_id
        d.mkdir(parents=True, exist_ok=True)
        return d


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
