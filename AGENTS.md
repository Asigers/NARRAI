# AGENTS.md — AI Video MVP

This repository implements a **script-driven AI narration video pipeline**: input a topic, output a publishable short video with synchronized voiceover, captions, and visuals in both 9:16 and 16:9.

## Architecture (MVP)

```
topic ─► script_pipeline (multi-step LLM, JSON schema validated)
        ─► voice_pipeline (TTS with word-level timestamps)
        ─► caption_aligner (script-driven, NOT ASR-driven)
        ─► asset_pipeline (stock + AI still frames)
        ─► timeline_builder (single source of truth)
        ─► ffmpeg_renderer (9:16 + 16:9 export)
```

The **timeline** is the single source of truth. Scripts, captions, voice tracks, and shots are all derived from the timeline — never independently generated.

## Layout

- `apps/api/src/domain/` — Pydantic data contracts. All cross-stage data flows through these models.
- `apps/api/src/services/` — Stage implementations (script, voice, caption, asset).
- `apps/api/src/render/` — Timeline builder and FFmpeg renderer.
- `apps/api/src/workflows/` — End-to-end orchestration (designed to migrate to Temporal).
- `apps/api/src/storage/` — Job persistence (local FS for MVP).
- `apps/api/src/api/` — FastAPI HTTP layer.
- `apps/api/src/cli.py` — Typer CLI for local runs.
- `ops/golden-dataset/` — Regression topics for quality gates.
- `ops/quality/` — Review checklist and human-fallback rules.
- `docs/` — Product spec, decisions, constraints.

## Hard rules
·
1. **No free-text between stages.** Every stage I/O is a typed Pydantic model.
2. **Captions are derived from the script + TTS timestamps, never from independent ASR.**
3. **FFmpeg is the renderer.** Do not introduce MoviePy or similar as a primary renderer.
4. **No full text-to-video as the main path.** B-roll, stock, and AI still frames first.
5. **9:16 and 16:9 share one master timeline.** Never re-plan shots per aspect ratio.
6. **Every stage output is persisted and re-runnable.** Local re-do must not require redoing prior stages.

## Dev

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env  # fill in keys
aivid generate "How transformers work" --duration 60
```

Run API: `uvicorn apps.api.src.api.main:app --reload`
