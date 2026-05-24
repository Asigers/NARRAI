"""Stage 3: caption track derived from script + TTS word timestamps.

Never ASR. We already know the exact words spoken (the script) and the
exact time each word is spoken (TTS word boundaries). We just chunk them
into readable cues that respect a max-chars-per-cue limit and natural
sentence breaks.
"""

from __future__ import annotations

import re

from ..domain.models import (
    CaptionCue,
    CaptionTrack,
    Language,
    ScriptDraft,
    VoiceClip,
    VoiceTrack,
)

# Max characters per cue (CJK gets a tighter limit since each char is wider).
_MAX_CHARS_EN = 42
_MAX_CHARS_ZH = 18
_SENTENCE_BREAK = re.compile(r"[\.!\?。！？;；]")


class CaptionAligner:
    def run(
        self, script: ScriptDraft, voice: VoiceTrack
    ) -> CaptionTrack:
        max_chars = _MAX_CHARS_ZH if script.language == Language.ZH else _MAX_CHARS_EN
        cues: list[CaptionCue] = []
        for scene, clip in zip(script.scenes, voice.clips, strict=True):
            cues.extend(
                self._chunk_scene(
                    scene_index=scene.index,
                    narration=scene.narration,
                    clip=clip,
                    language=script.language,
                    max_chars=max_chars,
                )
            )
        return CaptionTrack(cues=cues, language=script.language)

    def _chunk_scene(
        self,
        *,
        scene_index: int,
        narration: str,
        clip: VoiceClip,
        language: Language,
        max_chars: int,
    ) -> list[CaptionCue]:
        if not clip.words:
            # No timestamps (common for Chinese TTS) → split text into timed chunks.
            return _split_no_timing(
                narration=narration,
                duration_ms=clip.duration_ms,
                scene_index=scene_index,
                language=language,
                max_chars=max_chars,
            )

        cues: list[CaptionCue] = []
        buf: list = []  # list of WordTiming
        buf_chars = 0

        def flush() -> None:
            nonlocal buf, buf_chars
            if not buf:
                return
            text = _join_words(buf, language).strip()
            if text:
                cues.append(
                    CaptionCue(
                        scene_index=scene_index,
                        start_ms=buf[0].start_ms,
                        end_ms=buf[-1].end_ms,
                        text=text[:120],
                    )
                )
            buf = []
            buf_chars = 0

        for w in clip.words:
            token = w.word
            projected = buf_chars + len(token) + (1 if language == Language.EN and buf else 0)
            if buf and projected > max_chars:
                flush()
            buf.append(w)
            buf_chars = (
                buf_chars + len(token) + (1 if language == Language.EN and len(buf) > 1 else 0)
            )
            if _SENTENCE_BREAK.search(token):
                flush()
        flush()
        return cues


def _join_words(words: list, language: Language) -> str:
    if language == Language.ZH:
        return "".join(w.word for w in words)
    return " ".join(w.word for w in words)


def _split_no_timing(
    *,
    narration: str,
    duration_ms: int,
    scene_index: int,
    language: Language,
    max_chars: int,
) -> list[CaptionCue]:
    """Split a narration string into timed cues when no word timestamps exist.

    Algorithm:
      1. Split on sentence-ending punctuation (keeping the delimiter).
      2. Further split any remaining chunk that exceeds max_chars at a comma /
         pause punctuation, falling back to a hard split at max_chars.
      3. Distribute duration proportionally by character count.
    """
    text = narration.strip()
    if not text:
        return []

    # --- Step 1: sentence-level split (keep delimiter) ---
    parts: list[str] = []
    for segment in re.split(r"(?<=[。！？!?；;])", text):
        segment = segment.strip()
        if not segment:
            continue
        # --- Step 2: further split long segments ---
        while len(segment) > max_chars:
            # Try to break at a soft punctuation within the allowed window.
            break_at = max_chars
            for i in range(min(max_chars, len(segment)) - 1, max_chars // 2, -1):
                if re.search(r"[，,、 ]", segment[i]):
                    break_at = i + 1
                    break
            parts.append(segment[:break_at].strip())
            segment = segment[break_at:].strip()
        if segment:
            parts.append(segment)

    if not parts:
        return [CaptionCue(scene_index=scene_index, start_ms=0, end_ms=duration_ms, text=text[:max_chars])]

    # --- Step 3: proportional timing ---
    total_chars = sum(len(p) for p in parts)
    cues: list[CaptionCue] = []
    elapsed = 0
    for i, chunk in enumerate(parts):
        share = int(duration_ms * len(chunk) / total_chars)
        end = elapsed + share
        if i == len(parts) - 1:
            end = duration_ms  # last chunk absorbs rounding error
        cues.append(CaptionCue(
            scene_index=scene_index,
            start_ms=elapsed,
            end_ms=end,
            text=chunk,
        ))
        elapsed = end
    return cues
