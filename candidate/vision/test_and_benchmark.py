"""
Verification & CPU FPS Benchmark for Level 3 Vision Pipeline.

Runs:
  1. Synthetic rotated shape mask-geometry unit test (centroid, area, angle).
  2. End-to-end sample video test with absence/occlusion (TRACKING -> REACQUIRING -> LOST -> TRACKING),
     writing candidate/vision/out/tracks.jsonl and annotated.mp4.
  3. Sustained CPU FPS benchmark at 640x480 (>= 15 FPS required).
"""

from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

import cv2
import numpy as np

_VISION_DIR = Path(__file__).resolve().parent
if str(_VISION_DIR) not in sys.path:
    sys.path.insert(0, str(_VISION_DIR))

from grounder import VisionGrounder
from runner import iter_video_frames, run_pipeline
from segmenter_tracker import SegmenterTracker, extract_mask_geometry


def test_mask_geometry() -> None:
    h, w = 480, 640
    mask = np.zeros((h, w), dtype=np.uint8)
    true_cx, true_cy = 310.0, 225.0
    rw, rh = 120.0, 44.0
    true_angle = 32.5
    rect = ((true_cx, true_cy), (rw, rh), true_angle)
    box = np.int32(np.round(cv2.boxPoints(rect)))
    cv2.fillPoly(mask, [box], 255)

    geom = extract_mask_geometry(mask)
    cx, cy = geom["centroid_px"]
    area_expected = rw * rh
    area_err_pct = abs(geom["area_px"] - area_expected) / area_expected * 100.0
    angle_err = abs(geom["orientation_deg"] - true_angle)

    assert math.hypot(cx - true_cx, cy - true_cy) < 1.5, f"Centroid mismatch: {(cx, cy)}"
    assert area_err_pct < 2.0, f"Area error too high: {area_err_pct:.2f}%"
    assert angle_err < 1.5, f"Angle error too high: {angle_err:.2f} deg"
    print(
        f"[PASS] Synthetic mask geometry: centroid=({cx:.1f},{cy:.1f}), "
        f"area={geom['area_px']}px (err={area_err_pct:.2f}%), "
        f"angle={geom['orientation_deg']:.2f}deg (true={true_angle}deg)"
    )


def generate_sample_video(path: Path, n_frames: int = 90) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = 640, 480
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (w, h))
    for i in range(n_frames):
        frame = np.full((h, w, 3), (38, 42, 48), dtype=np.uint8)
        # Background distractor (blue square)
        cv2.rectangle(frame, (480, 320), (550, 390), (190, 80, 40), -1)

        # Target red rotated mug/block present in [0..34] and [56..89], absent in [35..55]
        if i < 35 or i >= 56:
            cx = 120 + i * 4.2
            cy = 240 + 45.0 * math.sin(i * 0.12)
            angle = -25.0 + i * 0.8
            box = np.int32(np.round(cv2.boxPoints(((cx, cy), (86, 46), angle))))
            cv2.fillPoly(frame, [box], (35, 35, 220))  # BGR red
        writer.write(frame)
    writer.release()


def test_end_to_end_and_absence() -> None:
    out_dir = _VISION_DIR / "out"
    sample_vid = out_dir / "sample_input.mp4"
    generate_sample_video(sample_vid, n_frames=90)

    tracks_path = run_pipeline(
        prompt="the red object moving across the table",
        frames=iter_video_frames(str(sample_vid)),
        out_dir=out_dir,
        offline=True,
        display=False,
    )
    records = [json.loads(line) for line in tracks_path.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 90, f"Expected 90 records, got {len(records)}"

    statuses = [r["status"] for r in records]
    absent_slice = records[40:54]
    assert all(r["status"] == "LOST" and r["area_px"] == 0 for r in absent_slice), (
        f"Expected LOST with area_px=0 during absence, got {[(r['frame_idx'], r['status'], r['area_px']) for r in absent_slice]}"
    )
    assert records[10]["status"] == "TRACKING" and records[10]["area_px"] > 500
    assert any(r["status"] == "TRACKING" for r in records[65:]), "Failed to re-acquire after re-entry"
    assert (out_dir / "annotated.mp4").is_file() and (out_dir / "annotated.mp4").stat().st_size > 1000
    print(
        f"[PASS] End-to-end sample video: 90 frames, absence->LOST verified, "
        f"re-acquisition->TRACKING verified, wrote {tracks_path.name} & annotated.mp4"
    )


def benchmark_fps(n_frames: int = 120) -> None:
    w, h = 640, 480
    tracker = SegmenterTracker(grounder=VisionGrounder(offline=True))
    frames = []
    for i in range(n_frames):
        frame = np.full((h, w, 3), (38, 42, 48), dtype=np.uint8)
        cx = 120 + (i % 60) * 6.0
        cy = 240 + 30.0 * math.sin(i * 0.1)
        box = np.int32(np.round(cv2.boxPoints(((cx, cy), (80, 44), 18.0))))
        cv2.fillPoly(frame, [box], (35, 35, 220))
        frames.append((frame, i * 33.33))

    latencies_ms = []
    for frame, ts in frames:
        t0 = time.perf_counter()
        tracker.process_frame(frame, ts, "the red object")
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    # Exclude frame 0 one-time bootstrap from steady-state latency stats
    steady = latencies_ms[1:]
    avg_ms = float(np.mean(steady))
    p95_ms = float(np.percentile(steady, 95))
    sustained_fps = 1000.0 / avg_ms
    assert sustained_fps >= 15.0, f"Sustained FPS {sustained_fps:.1f} < 15 FPS"
    print(
        f"[PASS] CPU Benchmark (640x480, {n_frames} frames): "
        f"avg={avg_ms:.2f}ms, p95={p95_ms:.2f}ms, sustained={sustained_fps:.1f} FPS (>= 15 FPS)"
    )


if __name__ == "__main__":
    test_mask_geometry()
    test_end_to_end_and_absence()
    benchmark_fps()
