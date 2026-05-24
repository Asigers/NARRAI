"""Stage 1: topic -> structured ScriptDraft via instructor + Pydantic.

instructor validates and retries automatically — no manual JSON parsing.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from ..domain.models import Language, ScriptDraft, ScriptScene, TopicBrief
from .llm import LLMClient


# ---------------------------------------------------------------------------
# Intermediate models: no extra="forbid" so instructor can add its fields,
# and no cross-field validators so partial retries stay clean.
# ---------------------------------------------------------------------------

class _SceneRaw(BaseModel):
    index: int
    narration: str = Field(min_length=4)
    visual_intent: str = Field(min_length=4)
    keywords: list[str] = Field(default_factory=list)
    on_screen_text: str | None = None


class _ScriptRaw(BaseModel):
    title: str = Field(min_length=3)
    hook: str = Field(min_length=3)
    scenes: list[_SceneRaw] = Field(min_length=3, max_length=12)
    cta: str | None = None


# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = (
    "You are a senior short-form video scriptwriter. "
    "You write tight, factual, energetic narration for vertical and horizontal social videos."
)

_USER_TEMPLATE = """\
Write a {duration_sec}-second narrated explainer video script.

Topic: {topic}
Audience: {audience}
Style: {style}
Language: {language}

Rules:
- scenes: {min_scenes}–{max_scenes} items, index starts at 0 and is contiguous.
- Total narration words ≈ {target_words} ({duration_sec}s at {wpm} wpm).
- Hook: specific and concrete, no "In this video".
- narration: speakable aloud, no bullets, no markdown.
- visual_intent: concrete shot description (subject + action + setting).
- on_screen_text: optional, ≤60 chars.
- All text in language: {language}."""


class ScriptPipeline:
    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm or LLMClient()

    def run(self, brief: TopicBrief) -> ScriptDraft:
        wpm = 165 if brief.language == Language.EN else 220
        target_words = max(40, int(brief.duration_sec * wpm / 60))
        min_scenes = 4 if brief.duration_sec <= 45 else 5
        max_scenes = 8 if brief.duration_sec <= 60 else 10

        raw: _ScriptRaw = self.llm.complete(
            response_model=_ScriptRaw,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": _USER_TEMPLATE.format(
                        duration_sec=brief.duration_sec,
                        topic=brief.topic,
                        audience=brief.audience,
                        style=brief.style,
                        language=brief.language.value,
                        min_scenes=min_scenes,
                        max_scenes=max_scenes,
                        target_words=target_words,
                        wpm=wpm,
                    ),
                },
            ],
            temperature=0.5,
            max_tokens=2048,
        )
        return self._to_draft(raw, brief)

    def _to_draft(self, raw: _ScriptRaw, brief: TopicBrief) -> ScriptDraft:
        scenes = [
            ScriptScene(
                index=i,
                narration=s.narration.strip(),
                visual_intent=s.visual_intent.strip(),
                keywords=[k.strip() for k in (s.keywords or [])][:6],
                on_screen_text=(s.on_screen_text.strip()[:80] if s.on_screen_text else None),
            )
            for i, s in enumerate(raw.scenes)  # re-index to guarantee contiguous
        ]
        return ScriptDraft(
            title=raw.title.strip()[:120],
            hook=raw.hook.strip()[:240],
            cta=(raw.cta.strip()[:160] if raw.cta else None),
            scenes=scenes,
            language=brief.language,
        )

