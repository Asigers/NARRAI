"""Stage 2: ScriptDraft -> VoiceTrack with per-word timestamps.

Default provider is edge-tts (free, zero-key, decent quality). It emits
WordBoundary events that give us word-level timestamps -- exactly what
the caption stage needs. Production swaps in a commercial provider via
the same VoiceProvider interface.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from pathlib import Path

from ..config import get_settings
from ..domain.models import Language, ScriptDraft, VoiceClip, VoiceTrack, WordTiming


class VoiceProvider(ABC):
    @abstractmethod
    async def synthesize(
        self, *, text: str, voice: str, out_path: Path
    ) -> tuple[int, list[WordTiming]]:
        """Return (duration_ms, word_timings)."""


class EdgeTTSProvider(VoiceProvider):
    async def synthesize(
        self, *, text: str, voice: str, out_path: Path
    ) -> tuple[int, list[WordTiming]]:
        import edge_tts  # imported lazily

        communicate = edge_tts.Communicate(text=text, voice=voice)
        words: list[WordTiming] = []
        out_path.parent.mkdir(parents=True, exist_ok=True)

        # Stream audio + word boundary events to file.
        with out_path.open("wb") as f:
            async for chunk in communicate.stream():
                ctype = chunk.get("type")
                if ctype == "audio":
                    f.write(chunk["data"])
                elif ctype == "WordBoundary":
                    # offset and duration are in 100-nanosecond units.
                    start_ms = int(chunk["offset"] / 10_000)
                    dur_ms = int(chunk["duration"] / 10_000)
                    words.append(
                        WordTiming(
                            word=str(chunk["text"]),
                            start_ms=start_ms,
                            end_ms=start_ms + dur_ms,
                        )
                    )

        duration_ms = words[-1].end_ms if words else _probe_duration_ms(out_path)
        return duration_ms, words


def _probe_duration_ms(path: Path) -> int:
    """Best-effort duration probe via ffprobe; falls back to 0."""
    import subprocess

    settings = get_settings()
    try:
        out = subprocess.check_output(
            [
                settings.ffprobe_bin,
                "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            text=True,
        )
        return int(float(out.strip()) * 1000)
    except Exception:
        return 0


class VoicePipeline:
    def __init__(self, provider: VoiceProvider | None = None) -> None:
        self.provider = provider or EdgeTTSProvider()

    def run(self, script: ScriptDraft, out_dir: Path) -> VoiceTrack:
        settings = get_settings()
        voice_id = (
            settings.tts_voice_zh if script.language == Language.ZH else settings.tts_voice_en
        )
        return asyncio.run(self._run_async(script, out_dir, voice_id))

    async def _run_async(
        self, script: ScriptDraft, out_dir: Path, voice_id: str
    ) -> VoiceTrack:
        clips: list[VoiceClip] = []
        total = 0
        for scene in script.scenes:
            audio_path = out_dir / f"scene_{scene.index:02d}.mp3"
            duration_ms, words = await self.provider.synthesize(
                text=scene.narration, voice=voice_id, out_path=audio_path
            )
            clips.append(
                VoiceClip(
                    scene_index=scene.index,
                    audio_path=str(audio_path),
                    duration_ms=duration_ms,
                    words=words,
                    voice_id=voice_id,
                )
            )
            total += duration_ms
        return VoiceTrack(clips=clips, total_duration_ms=total)
