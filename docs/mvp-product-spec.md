# MVP Product Spec

## Scope (v0.1)

- **Type**: narrated explainer ("口播解说型") videos.
- **Length**: 45–90 seconds, 6–10 scenes.
- **Single narrator**, single language per video (zh or en).
- **Two exports per job**: 9:16 (vertical) and 16:9 (horizontal) from one master timeline.
- **Allowed human touch**: post-generation micro-edits (swap voice, replace a shot, regen a single scene). Default flow is fully automatic.

## Quality gates (must pass before promotion)

| # | Metric                              | Target                              |
|---|-------------------------------------|-------------------------------------|
| 1 | Script schema validity              | 100% on golden set                  |
| 2 | TTS naturalness (human MOS)         | ≥ 4.0 / 5                           |
| 3 | Caption alignment offset            | ≤ 200 ms p95                        |
| 4 | Render success rate                 | ≥ 98%                               |
| 5 | Cost per finished video             | ≤ target budget (configurable)      |
| 6 | End-to-end wall time (60s video)    | ≤ 5 min p95                         |

## Out of scope (v0.1)

- Full text-to-video as the main visual path.
- Custom digital humans or face swap.
- Multi-speaker dialogue.
- Complex timeline editor in the UI.
- ASR-driven captions (captions are derived from script + TTS timestamps).
- Realtime / live rendering.

## Human fallback nodes

1. **Fact-sensitive topics** (finance, medical, legal, news) → content review before publish.
2. **Long videos** (> 90s) → shot-consistency review.
3. **Low-confidence captions** (alignment confidence below threshold) → editor pass.
4. **TTS anomaly** (unusual pauses or pronunciation flags) → swap voice or re-synthesize segment.
5. **Cost overrun** (single job exceeds budget) → halt and notify.

## Decisions log

- LLM: any OpenAI-compatible endpoint with strong JSON schema adherence.
- TTS default: `edge-tts` for zero-key dev; production swaps to a commercial TTS with word-level timestamps and SSML control.
- Captions: derived from script + TTS-provided timestamps. If the TTS provider doesn't return timestamps, run forced alignment — never independent ASR.
- Visuals: stock library first → AI still frames → AI video only for hero/transition shots.
- Renderer: FFmpeg subprocess. No MoviePy as primary.
- Orchestration: in-process async pipeline for MVP; designed to lift into Temporal without changing stage contracts.
