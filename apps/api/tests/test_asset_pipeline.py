from __future__ import annotations

from pathlib import Path

import httpx

from apps.api.src.domain.models import AssetKind
from apps.api.src.services.asset_pipeline import AssetPipeline, _AssetCandidate


def test_score_candidate_prefers_high_quality_video():
    pipeline = AssetPipeline()

    strong = pipeline._score_candidate(
        kind=AssetKind.STOCK_VIDEO,
        width=1920,
        height=1080,
        duration_sec=8,
        result_rank=0,
        query_rank=0,
    )
    weak = pipeline._score_candidate(
        kind=AssetKind.STOCK_VIDEO,
        width=640,
        height=360,
        duration_sec=2,
        result_rank=4,
        query_rank=1,
    )

    assert strong > weak


def test_pick_best_pexels_candidate_uses_query_fallback(monkeypatch):
    pipeline = AssetPipeline()
    seen: list[str] = []

    def fake_search(query: str, query_rank: int) -> list[_AssetCandidate]:
        seen.append(query)
        if query == "orbital sunrise":
            return []
        if query == "earth horizon":
            return [
                _AssetCandidate(
                    kind=AssetKind.STOCK_VIDEO,
                    url="https://example.com/earth.mp4",
                    width=1920,
                    height=1080,
                    attribution="Pexels / demo",
                    duration_sec=8,
                    extension=".mp4",
                    score=72.0,
                )
            ]
        return []

    monkeypatch.setattr(pipeline, "_search_pexels_candidates", fake_search)

    candidate = pipeline._pick_best_pexels_candidate(["orbital sunrise", "earth horizon"])

    assert seen == ["orbital sunrise", "earth horizon"]
    assert candidate is not None
    assert candidate.url == "https://example.com/earth.mp4"


def test_download_reuses_cached_asset(monkeypatch, tmp_path):
    pipeline = AssetPipeline()
    pipeline.settings.workspace_dir = tmp_path / "workspace"

    calls = {"count": 0}

    class FakeStream:
        def __enter__(self):
            calls["count"] += 1
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def raise_for_status(self) -> None:
            return None

        def iter_bytes(self):
            yield b"video-bytes"

    def fake_stream(method: str, url: str, timeout: int, follow_redirects: bool):
        assert method == "GET"
        assert url == "https://example.com/demo.mp4"
        assert timeout == 60
        assert follow_redirects is True
        return FakeStream()

    monkeypatch.setattr(httpx, "stream", fake_stream)

    first = pipeline._download(
        url="https://example.com/demo.mp4",
        out_path=tmp_path / "job-a" / "scene_00_video.mp4",
        kind=AssetKind.STOCK_VIDEO,
        scene_index=0,
        attribution="Pexels / demo",
        width=1920,
        height=1080,
    )
    second = pipeline._download(
        url="https://example.com/demo.mp4",
        out_path=tmp_path / "job-b" / "scene_00_video.mp4",
        kind=AssetKind.STOCK_VIDEO,
        scene_index=0,
        attribution="Pexels / demo",
        width=1920,
        height=1080,
    )

    assert calls["count"] == 1
    assert Path(first.path).read_bytes() == b"video-bytes"
    assert Path(second.path).read_bytes() == b"video-bytes"