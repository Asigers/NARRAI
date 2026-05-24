"""Stage 4: pick or generate a visual per scene.

MVP strategy (in order of preference):
  1. Pexels stock video matching scene keywords.
  2. Pexels stock photo.
  3. Solid-color placeholder card with the scene's on_screen_text or title.

AI image / video generation is intentionally left as a clean extension point;
no half-baked text-to-video shortcuts.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha1
from pathlib import Path
from shutil import copy2
from urllib.parse import urlparse

import httpx

from ..config import get_settings
from ..domain.models import AssetKind, AssetPlan, SceneAsset, ScriptDraft

_PEXELS_VIDEO_URL = "https://api.pexels.com/videos/search"
_PEXELS_PHOTO_URL = "https://api.pexels.com/v1/search"
_PEXELS_RESULTS_PER_QUERY = 6
_TARGET_ASPECT_RATIOS = (9 / 16, 16 / 9)


@dataclass(frozen=True)
class _AssetCandidate:
    kind: AssetKind
    url: str
    width: int | None
    height: int | None
    attribution: str | None
    duration_sec: float | None
    extension: str
    score: float


class AssetPipeline:
    def __init__(self) -> None:
        self.settings = get_settings()

    def run(self, script: ScriptDraft, out_dir: Path) -> AssetPlan:
        out_dir.mkdir(parents=True, exist_ok=True)
        assets: list[SceneAsset] = []
        for scene in script.scenes:
            asset = self._pick_for_scene(
                scene_index=scene.index,
                query_variants=self._build_query_variants(scene.keywords, scene.visual_intent),
                fallback_text=scene.on_screen_text or scene.visual_intent[:60],
                out_dir=out_dir,
            )
            assets.append(asset)
        return AssetPlan(assets=assets)

    def _pick_for_scene(
        self,
        *,
        scene_index: int,
        query_variants: list[str],
        fallback_text: str,
        out_dir: Path,
    ) -> SceneAsset:
        if self.settings.pexels_api_key:
            try:
                candidate = self._pick_best_pexels_candidate(query_variants)
                if candidate:
                    out_name = (
                        f"scene_{scene_index:02d}_video.mp4"
                        if candidate.kind == AssetKind.STOCK_VIDEO
                        else f"scene_{scene_index:02d}_image{candidate.extension}"
                    )
                    return self._download(
                        url=candidate.url,
                        out_path=out_dir / out_name,
                        kind=candidate.kind,
                        scene_index=scene_index,
                        attribution=candidate.attribution,
                        width=candidate.width,
                        height=candidate.height,
                    )
            except Exception:
                pass
        # Final fallback: a solid-color spec; ffmpeg renderer will synthesize it.
        return SceneAsset(
            scene_index=scene_index,
            kind=AssetKind.SOLID_COLOR,
            path=f"color:0x101522:text={fallback_text}",
            source="placeholder",
        )

    # ---- pexels ----------------------------------------------------------
    def _pexels_headers(self) -> dict[str, str]:
        return {"Authorization": self.settings.pexels_api_key}

    def _build_query_variants(self, keywords: list[str], visual_intent: str) -> list[str]:
        variants: list[str] = []

        def add(text: str) -> None:
            query = " ".join(text.split()).strip()
            if len(query) >= 3 and query not in variants:
                variants.append(query[:120])

        if keywords:
            add(" ".join(keywords[:4]))
            if len(keywords) > 2:
                add(" ".join(keywords[:2]))

        add(visual_intent)
        short_clause = visual_intent.split(",", 1)[0].split(";", 1)[0].strip()
        if short_clause and short_clause != visual_intent:
            add(short_clause)

        return variants or ["generic explainer visual"]

    def _pick_best_pexels_candidate(
        self, query_variants: list[str]
    ) -> _AssetCandidate | None:
        best: _AssetCandidate | None = None
        for query_rank, query in enumerate(query_variants):
            candidates = self._search_pexels_candidates(query, query_rank)
            for candidate in candidates:
                if best is None or candidate.score > best.score:
                    best = candidate
        return best

    def _search_pexels_candidates(
        self, query: str, query_rank: int
    ) -> list[_AssetCandidate]:
        with httpx.Client(timeout=30) as client:
            return self._search_pexels_video_candidates(client, query, query_rank) + self._search_pexels_photo_candidates(
                client, query, query_rank
            )

    def _search_pexels_video_candidates(
        self, client: httpx.Client, query: str, query_rank: int
    ) -> list[_AssetCandidate]:
        with httpx.Client(timeout=30) as c:
            r = client.get(
                _PEXELS_VIDEO_URL,
                params={"query": query, "per_page": _PEXELS_RESULTS_PER_QUERY},
                headers=self._pexels_headers(),
            )
            if r.status_code != 200:
                return []
            videos = r.json().get("videos") or []
            candidates: list[_AssetCandidate] = []
            for result_rank, video in enumerate(videos):
                chosen = self._pick_best_video_file(video.get("video_files") or [])
                if not chosen:
                    continue
                candidates.append(
                    _AssetCandidate(
                        kind=AssetKind.STOCK_VIDEO,
                        url=chosen["link"],
                        width=chosen.get("width"),
                        height=chosen.get("height"),
                        attribution=f"Pexels / {video.get('user', {}).get('name', 'unknown')}",
                        duration_sec=float(video.get("duration") or 0) or None,
                        extension=".mp4",
                        score=self._score_candidate(
                            kind=AssetKind.STOCK_VIDEO,
                            width=chosen.get("width"),
                            height=chosen.get("height"),
                            duration_sec=float(video.get("duration") or 0) or None,
                            result_rank=result_rank,
                            query_rank=query_rank,
                        ),
                    )
                )
            return candidates

    def _search_pexels_photo_candidates(
        self, client: httpx.Client, query: str, query_rank: int
    ) -> list[_AssetCandidate]:
        with httpx.Client(timeout=30) as c:
            r = client.get(
                _PEXELS_PHOTO_URL,
                params={"query": query, "per_page": _PEXELS_RESULTS_PER_QUERY},
                headers=self._pexels_headers(),
            )
            if r.status_code != 200:
                return []
            photos = r.json().get("photos") or []
            candidates: list[_AssetCandidate] = []
            for result_rank, photo in enumerate(photos):
                url = photo.get("src", {}).get("large2x") or photo.get("src", {}).get("large")
                if not url:
                    continue
                candidates.append(
                    _AssetCandidate(
                        kind=AssetKind.STOCK_IMAGE,
                        url=url,
                        width=photo.get("width"),
                        height=photo.get("height"),
                        attribution=f"Pexels / {photo.get('photographer', 'unknown')}",
                        duration_sec=None,
                        extension=self._infer_extension(url, AssetKind.STOCK_IMAGE),
                        score=self._score_candidate(
                            kind=AssetKind.STOCK_IMAGE,
                            width=photo.get("width"),
                            height=photo.get("height"),
                            duration_sec=None,
                            result_rank=result_rank,
                            query_rank=query_rank,
                        ),
                    )
                )
            return candidates

    def _pick_best_video_file(self, files: list[dict]) -> dict | None:
        mp4_files = [f for f in files if f.get("file_type") == "video/mp4"]
        if not mp4_files:
            return None
        capped = [f for f in mp4_files if max(f.get("width") or 0, f.get("height") or 0) <= 2560]
        pool = capped or mp4_files
        return max(pool, key=lambda f: ((f.get("width") or 0) * (f.get("height") or 0), f.get("width") or 0))

    def _score_candidate(
        self,
        *,
        kind: AssetKind,
        width: int | None,
        height: int | None,
        duration_sec: float | None,
        result_rank: int,
        query_rank: int,
    ) -> float:
        if not width or not height:
            return -1.0

        resolution_score = 35.0 * min(1.0, min(width, height) / 1080.0)
        flexibility_score = 30.0 * self._cross_aspect_fill_ratio(width, height)
        rank_score = max(0.0, 12.0 - (result_rank * 1.5))
        query_score = max(0.0, 8.0 - (query_rank * 3.0))
        motion_score = 10.0 if kind == AssetKind.STOCK_VIDEO else 0.0

        duration_score = 0.0
        if kind == AssetKind.STOCK_VIDEO and duration_sec is not None:
            if duration_sec >= 6:
                duration_score = 8.0
            elif duration_sec >= 3:
                duration_score = 4.0
            else:
                duration_score = -6.0

        return resolution_score + flexibility_score + rank_score + query_score + motion_score + duration_score

    def _cross_aspect_fill_ratio(self, width: int, height: int) -> float:
        source_ratio = width / height
        return min(self._fit_ratio(source_ratio, target_ratio) for target_ratio in _TARGET_ASPECT_RATIOS)

    def _fit_ratio(self, source_ratio: float, target_ratio: float) -> float:
        return min(source_ratio / target_ratio, target_ratio / source_ratio)

    def _infer_extension(self, url: str, kind: AssetKind) -> str:
        suffix = Path(urlparse(url).path).suffix.lower()
        if suffix in {".jpg", ".jpeg", ".png", ".webp", ".mp4"}:
            return suffix
        return ".mp4" if kind == AssetKind.STOCK_VIDEO else ".jpg"

    def _cache_path(self, url: str, kind: AssetKind, out_path: Path) -> Path:
        cache_dir = self.settings.workspace_dir / "asset_cache" / kind.value
        cache_dir.mkdir(parents=True, exist_ok=True)
        digest = sha1(url.encode("utf-8")).hexdigest()[:20]
        return cache_dir / f"{digest}{self._infer_extension(url, kind) or out_path.suffix}"

    def _download(
        self,
        *,
        url: str,
        out_path: Path,
        kind: AssetKind,
        scene_index: int,
        attribution: str | None,
        width: int | None,
        height: int | None,
    ) -> SceneAsset:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path = self._cache_path(url, kind, out_path)
        if not cache_path.exists() or cache_path.stat().st_size == 0:
            tmp_path = cache_path.with_suffix(cache_path.suffix + ".part")
            with httpx.stream("GET", url, timeout=60, follow_redirects=True) as r:
                r.raise_for_status()
                with tmp_path.open("wb") as f:
                    for chunk in r.iter_bytes():
                        f.write(chunk)
            tmp_path.replace(cache_path)

        if not out_path.exists() or out_path.stat().st_size == 0:
            copy2(cache_path, out_path)

        return SceneAsset(
            scene_index=scene_index,
            kind=kind,
            path=str(out_path),
            source="pexels",
            attribution=attribution,
            width=width,
            height=height,
        )
