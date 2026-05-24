"""Schema-level guarantees for the cross-stage contracts."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from apps.api.src.domain.models import (
    AspectRatio,
    AssetKind,
    AssetPlan,
    CaptionCue,
    CaptionTrack,
    Language,
    SceneAsset,
    ScriptDraft,
    ScriptScene,
    TopicBrief,
    VoiceClip,
    VoiceTrack,
    WordTiming,
)
from apps.api.src.render.timeline_builder import TimelineBuilder


def test_topic_brief_rejects_short_topic():
    with pytest.raises(ValidationError):
        TopicBrief(topic="ab")


def test_script_scene_indices_must_be_contiguous():
    with pytest.raises(ValidationError):
        ScriptDraft(
            title="title",
            hook="hook",
            language=Language.EN,
            scenes=[
                ScriptScene(index=0, narration="a a a a", visual_intent="x x x x"),
                ScriptScene(index=2, narration="b b b b", visual_intent="y y y y"),
                ScriptScene(index=3, narration="c c c c", visual_intent="z z z z"),
            ],
        )


def _mini_inputs():
    script = ScriptDraft(
        title="title",
        hook="hello",
        language=Language.EN,
        scenes=[
            ScriptScene(index=0, narration="hello world", visual_intent="a calm sky"),
            ScriptScene(index=1, narration="goodbye world", visual_intent="a busy street"),
            ScriptScene(index=2, narration="thank you", visual_intent="a sunrise"),
        ],
    )
    voice = VoiceTrack(
        clips=[
            VoiceClip(
                scene_index=i,
                audio_path=f"/tmp/s{i}.mp3",
                duration_ms=1000,
                voice_id="v1",
                words=[
                    WordTiming(word="hello", start_ms=0, end_ms=500),
                    WordTiming(word="world", start_ms=500, end_ms=1000),
                ],
            )
            for i in range(3)
        ],
        total_duration_ms=3000,
    )
    captions = CaptionTrack(
        language=Language.EN,
        cues=[
            CaptionCue(scene_index=i, start_ms=0, end_ms=1000, text=f"cue {i}")
            for i in range(3)
        ],
    )
    assets = AssetPlan(
        assets=[
            SceneAsset(
                scene_index=i,
                kind=AssetKind.SOLID_COLOR,
                path="color:0x101522:text=demo",
                source="placeholder",
            )
            for i in range(3)
        ]
    )
    return script, voice, captions, assets


def test_timeline_builder_chains_shots_back_to_back():
    script, voice, captions, assets = _mini_inputs()
    tl = TimelineBuilder().build(
        script=script, voice=voice, captions=captions, assets=assets
    )
    assert tl.total_duration_ms == 3000
    assert [s.start_ms for s in tl.shots] == [0, 1000, 2000]
    assert [s.end_ms for s in tl.shots] == [1000, 2000, 3000]
    # Cues should be offset to global timeline.
    assert tl.shots[1].captions[0].start_ms == 1000
    assert tl.shots[1].captions[0].end_ms == 2000


def test_aspect_ratio_enum_values():
    assert AspectRatio("9:16") is AspectRatio.VERTICAL_9_16
    assert AspectRatio("16:9") is AspectRatio.HORIZONTAL_16_9
