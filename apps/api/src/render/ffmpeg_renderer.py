"""FFmpeg-based renderer.

Renders one Timeline into one MP4 per target AspectRatio.
Implementation strategy:
  - Per shot, normalize the visual asset to a clip of exact length matching
    the voice clip (loop-and-trim for images, trim-or-loop for videos).
  - Burn captions as a drawtext overlay (no separate .srt needed at MVP).
  - Concat normalized clips with the concat demuxer.
  - Mux the concatenated audio track.
"""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

from ..config import get_settings
from ..domain.models import (
    AspectRatio,
    AssetKind,
    RenderOutput,
    Timeline,
    TimelineShot,
)


# (width, height) for each aspect at MVP quality.
_DIMENSIONS: dict[AspectRatio, tuple[int, int]] = {
    AspectRatio.VERTICAL_9_16: (1080, 1920),
    AspectRatio.HORIZONTAL_16_9: (1920, 1080),
}

# Font candidates tried in order; first existing file wins.
_FONT_CANDIDATES = [
    # macOS — Latin + CJK
    "/Library/Fonts/Arial Unicode.ttf",
    # macOS — Latin (no space in name, most reliable fallback)
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    # macOS — CJK fallback
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    # Linux / conda
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
]


def _detect_font() -> str:
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    raise RuntimeError(
        "No suitable caption font found. Set CAPTION_FONT in .env to a TTF/TTC path."
    )


class FFmpegRenderer:
    def __init__(self) -> None:
        self.settings = get_settings()
        font_cfg = getattr(self.settings, "caption_font", None)
        self._font: str = font_cfg if font_cfg else _detect_font()

    def render(
        self, *, timeline: Timeline, aspect: AspectRatio, work_dir: Path
    ) -> RenderOutput:
        width, height = _DIMENSIONS[aspect]
        shots_dir = work_dir / f"shots_{aspect.value.replace(':', 'x')}"
        shots_dir.mkdir(parents=True, exist_ok=True)

        shot_paths: list[Path] = []
        for shot in timeline.shots:
            out = shots_dir / f"shot_{shot.scene_index:02d}.mp4"
            self._render_shot(shot, out, width, height)
            shot_paths.append(out)

        concat_list = shots_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.resolve().as_posix()}'" for p in shot_paths) + "\n"
        )

        final = work_dir / f"final_{aspect.value.replace(':', 'x')}.mp4"
        cmd = [
            self.settings.ffmpeg_bin, "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(concat_list),
            "-c", "copy",
            str(final),
        ]
        self._run(cmd)

        return RenderOutput(
            aspect=aspect,
            path=str(final),
            width=width,
            height=height,
            duration_ms=timeline.total_duration_ms,
        )

    # ------------------------------------------------------------------
    # Per-shot rendering
    # ------------------------------------------------------------------
    def _render_shot(
        self, shot: TimelineShot, out_path: Path, width: int, height: int
    ) -> None:
        duration_s = shot.duration_ms / 1000.0
        asset = shot.asset

        # 1. Visual input args.
        input_args, vfilter = self._visual_input(asset, width, height, duration_s)

        # 2. Burn captions.
        vfilter = self._with_captions(vfilter, shot, width, height)

        # 3. Audio input.
        audio_args = ["-i", shot.voice.audio_path]

        cmd = [
            self.settings.ffmpeg_bin, "-y",
            *input_args,
            *audio_args,
            "-filter_complex", vfilter,
            "-map", "[v]", "-map", f"{self._audio_input_idx(input_args)}:a:0",
            "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k",
            "-r", "30",
            "-shortest",
            "-t", f"{duration_s:.3f}",
            str(out_path),
        ]
        self._run(cmd)

    def _audio_input_idx(self, input_args: list[str]) -> int:
        # Number of "-i" entries in input_args == index of next (audio) input.
        return sum(1 for a in input_args if a == "-i")

    def _visual_input(
        self, asset, width: int, height: int, duration_s: float
    ) -> tuple[list[str], str]:
        """Return (input args, filter graph that produces [v])."""
        scale_pad = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"setsar=1"
        )

        if asset.kind == AssetKind.STOCK_VIDEO or asset.kind == AssetKind.AI_VIDEO:
            inp = ["-stream_loop", "-1", "-i", asset.path]
            f = f"[0:v]{scale_pad},trim=duration={duration_s:.3f},setpts=PTS-STARTPTS[v0]"
            return inp, f + ";[v0]null[v]"

        if asset.kind in (AssetKind.STOCK_IMAGE, AssetKind.AI_IMAGE):
            inp = ["-loop", "1", "-t", f"{duration_s:.3f}", "-i", asset.path]
            f = f"[0:v]{scale_pad}[v0]"
            return inp, f + ";[v0]null[v]"

        # SOLID_COLOR placeholder: lavfi color source.
        # asset.path format: "color:0xRRGGBB:text=..."
        color = "0x101522"
        text = ""
        try:
            _, color, text_kv = asset.path.split(":", 2)
            text = text_kv.split("=", 1)[1] if text_kv.startswith("text=") else ""
        except ValueError:
            pass
        inp = [
            "-f", "lavfi", "-t", f"{duration_s:.3f}",
            "-i", f"color=c={color}:s={width}x{height}:r=30",
        ]
        font_part = f"fontfile={_escape_fontpath(self._font)}:"
        f = (
            f"[0:v]drawtext={font_part}"
            f"text={_drawtext_escape(text)}:"
            f"fontcolor=white:fontsize={int(height*0.06)}:"
            f"x=(w-text_w)/2:y=(h-text_h)/2[v]"
        )
        return inp, f

    def _with_captions(
        self, vfilter: str, shot: TimelineShot, width: int, height: int
    ) -> str:
        if not shot.captions:
            return vfilter
        # Rename trailing [v] to [vbase], then chain one drawtext per cue.
        base = vfilter.rsplit("[v]", 1)
        if len(base) != 2:
            return vfilter  # defensive: leave as-is
        head = base[0] + "[vbase]" + base[1]

        font_size = max(24, int(width * 0.032))   # conservative: CJK chars are ~1em wide
        y_pos = int(height * 0.83)                 # bottom area with safe margin
        chain_parts: list[str] = []
        last_label = "vbase"
        for i, cue in enumerate(shot.captions):
            local_start = max(0.0, (cue.start_ms - shot.start_ms) / 1000.0)
            local_end = max(local_start, (cue.end_ms - shot.start_ms) / 1000.0)
            next_label = "v" if i == len(shot.captions) - 1 else f"vc{i}"
            font_part = f"fontfile={_escape_fontpath(self._font)}:"
            chain_parts.append(
                f"[{last_label}]drawtext="
                f"{font_part}"
                f"text={_drawtext_escape(cue.text)}:"
                f"fontcolor=white:fontsize={font_size}:"
                f"box=1:boxcolor=black@0.55:boxborderw=12:"
                f"x=(w-text_w)/2:y={y_pos}:"
                f"fix_bounds=1:"
                f"enable='between(t,{local_start:.3f},{local_end:.3f})'"
                f"[{next_label}]"
            )
            last_label = next_label
        return head + ";" + ";".join(chain_parts)

    # ------------------------------------------------------------------
    def _run(self, cmd: list[str]) -> None:
        try:
            subprocess.run(cmd, check=True, capture_output=True)
        except subprocess.CalledProcessError as e:
            stderr = e.stderr.decode("utf-8", errors="replace") if e.stderr else ""
            raise RuntimeError(
                f"ffmpeg failed ({e.returncode}): {' '.join(shlex.quote(c) for c in cmd)}\n{stderr[-1200:]}"
            ) from e


def _drawtext_escape(text: str) -> str:
    """Escape text for ffmpeg drawtext filter (value enclosed in single quotes).

    FFmpeg 4.x single-quoted option values only recognize \\ and \' as escapes,
    but behaviour around \' is inconsistent across versions. The safest approach:
    replace the ASCII apostrophe with the visually identical Unicode right single
    quotation mark (U+2019), then escape the remaining special chars.
    """
    if not text:
        return "''"
    # Swap ASCII apostrophe for Unicode lookalike — no escaping needed.
    t = text.replace("'", "\u2019")
    # Escape in order: backslash first, then FFmpeg filter-string metacharacters.
    t = t.replace("\\", "\\\\")
    t = t.replace(":", r"\:")
    t = t.replace("%", r"\%")
    t = t.replace("[", r"\[")
    t = t.replace("]", r"\]")
    return f"'{t}'"


def _escape_fontpath(path: str) -> str:
    """Wrap a font file path for use as a drawtext fontfile= value.

    Encloses in single quotes so spaces in the path are safe.
    Only \\ and \\' need escaping inside FFmpeg single-quoted values.
    """
    p = path.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{p}'"
