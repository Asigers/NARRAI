"""Build the master Timeline that drives the renderer.

One timeline drives both 9:16 and 16:9. Per-aspect adaptation happens in
the renderer (crop/pad/safe area), never in the plan.
"""

from __future__ import annotations

from ..domain.models import (
    AssetPlan,
    CaptionCue,
    CaptionTrack,
    ScriptDraft,
    Timeline,
    TimelineShot,
    VoiceTrack,
)


class TimelineBuilder:
    def build(
        self,
        *,
        script: ScriptDraft,
        voice: VoiceTrack,
        captions: CaptionTrack,
        assets: AssetPlan,
    ) -> Timeline:
        assets_by_scene = {a.scene_index: a for a in assets.assets}
        cues_by_scene: dict[int, list[CaptionCue]] = {}
        for cue in captions.cues:
            cues_by_scene.setdefault(cue.scene_index, []).append(cue)

        cursor_ms = 0
        shots: list[TimelineShot] = []
        for scene, clip in zip(script.scenes, voice.clips, strict=True):
            start = cursor_ms
            end = start + clip.duration_ms
            # Offset scene-local cues to global timeline.
            cues = [
                CaptionCue(
                    scene_index=scene.index,
                    start_ms=start + c.start_ms,
                    end_ms=start + c.end_ms,
                    text=c.text,
                )
                for c in cues_by_scene.get(scene.index, [])
            ]
            shots.append(
                TimelineShot(
                    scene_index=scene.index,
                    start_ms=start,
                    end_ms=end,
                    asset=assets_by_scene[scene.index],
                    voice=clip,
                    captions=cues,
                )
            )
            cursor_ms = end

        return Timeline(
            shots=shots, total_duration_ms=cursor_ms, language=script.language
        )
