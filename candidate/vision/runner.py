"""
Unified Runner for Level 3 Live & Video Prompt-Driven Segmentation (Level 3).

Usage:
  python candidate/vision/runner.py --prompt "the red coffee mug" --video path/to/video.mp4
  python candidate/vision/runner.py --prompt "the red coffee mug" --live 0
  python candidate/vision/runner.py --prompt "the blue block" --live path/to/frames_dir
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Iterator, Tuple

import cv2
import numpy as np

# Ensure local imports work regardless of CWD
_VISION_DIR = Path(__file__).resolve().parent
if str(_VISION_DIR) not in sys.path:
    sys.path.insert(0, str(_VISION_DIR))

from grounder import VisionGrounder
from segmenter_tracker import SegmenterTracker, draw_overlay


def iter_video_frames(video_path: str) -> Iterator[Tuple[np.ndarray, float]]:
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    idx = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            ts_ms = (idx / fps) * 1000.0
            yield frame, ts_ms
            idx += 1
    finally:
        cap.release()


def iter_live_frames(source: str, max_frames: int = 0) -> Iterator[Tuple[np.ndarray, float]]:
    src_path = Path(source)
    if src_path.is_dir():
        files = sorted(
            [p for p in src_path.iterdir() if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".bmp"}]
        )
        t_start = time.perf_counter()
        for i, fp in enumerate(files):
            if max_frames > 0 and i >= max_frames:
                break
            frame = cv2.imread(str(fp))
            if frame is not None:
                yield frame, (time.perf_counter() - t_start) * 1000.0
        return

    cam_idx = int(source) if source.isdigit() else source
    cap = cv2.VideoCapture(cam_idx)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open live source: {source}")
    t_start = time.perf_counter()
    count = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            yield frame, (time.perf_counter() - t_start) * 1000.0
            count += 1
            if max_frames > 0 and count >= max_frames:
                break
    finally:
        cap.release()


def run_pipeline(
    prompt: str,
    frames: Iterator[Tuple[np.ndarray, float]],
    out_dir: Path,
    offline: Optional[bool] = None,
    display: bool = False,
    fps_out: float = 30.0,
) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    tracks_path = out_dir / "tracks.jsonl"
    video_out_path = out_dir / "annotated.mp4"

    tracker = SegmenterTracker(grounder=VisionGrounder(offline=offline))
    writer = None

    with tracks_path.open("w", encoding="utf-8") as f_out:
        for frame, ts_ms in frames:
            result = tracker.process_frame(frame, ts_ms, prompt)
            f_out.write(json.dumps(result) + "\n")
            vis = draw_overlay(frame, result, tracker.last_mask)

            if writer is None:
                h, w = vis.shape[:2]
                fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                writer = cv2.VideoWriter(str(video_out_path), fourcc, fps_out, (w, h))
            writer.write(vis)

            if display:
                try:
                    cv2.imshow("PROJECT ATLAS - Level 3 Vision", vis)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break
                except cv2.error:
                    print(
                        "[WARN] OpenCV GUI display unavailable (headless OpenCV build); "
                        "continuing without window preview (saving annotated.mp4 & tracks.jsonl)."
                    )
                    display = False

    if writer is not None:
        writer.release()
    if display:
        try:
            cv2.destroyAllWindows()
        except cv2.error:
            pass
    return tracks_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Project Atlas Level 3 Vision Pipeline")
    parser.add_argument("--prompt", required=True, help="Plain-English description of target object")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--video", help="Path to input video file")
    group.add_argument("--live", help="Camera index (e.g. 0), stream URL, or frame directory")
    parser.add_argument("--out-dir", default=str(_VISION_DIR / "out"), help="Output directory")
    parser.add_argument("--offline", action="store_true", help="Force offline/mock grounding mode")
    parser.add_argument("--display", action="store_true", help="Show live preview window")
    parser.add_argument("--max-frames", type=int, default=0, help="Optional frame cap for live mode")
    args = parser.parse_args()

    frames = (
        iter_video_frames(args.video)
        if args.video
        else iter_live_frames(args.live, max_frames=args.max_frames)
    )
    tracks = run_pipeline(
        prompt=args.prompt,
        frames=frames,
        out_dir=Path(args.out_dir),
        offline=True if args.offline else None,
        display=args.display,
    )
    print(f"Done. Wrote tracks to {tracks}")


if __name__ == "__main__":
    main()
