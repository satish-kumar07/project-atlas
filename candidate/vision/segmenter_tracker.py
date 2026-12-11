"""
High-FPS Local Segmentation, Mask Cleaning & Spatial Geometry Tracker (Level 3).

Exposes `process_frame(frame, timestamp_ms, description) -> dict` for both
video files and live frame-by-frame streams.
"""

from __future__ import annotations

import math
import time
from typing import Any, Dict, Optional, Tuple

import cv2
import numpy as np

from grounder import GroundingResult, VisionGrounder


def clean_binary_mask(
    raw_mask: np.ndarray,
    min_area_px: int = 36,
    predicted_centroid: Optional[Tuple[float, float]] = None,
    max_jump_px: Optional[float] = None,
) -> np.ndarray:
    """
    Apply morphological open/close and select the best connected component.
    Returns a uint8 binary mask (0 or 255).
    """
    if raw_mask.dtype != np.uint8:
        raw_mask = raw_mask.astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    opened = cv2.morphologyEx(raw_mask, cv2.MORPH_OPEN, kernel)
    closed = cv2.morphologyEx(opened, cv2.MORPH_CLOSE, kernel)

    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(closed)
    best_idx = -1
    best_score = -1.0

    for i in range(1, num_labels):
        area = float(stats[i, cv2.CC_STAT_AREA])
        if area < min_area_px:
            continue
        cx, cy = float(centroids[i][0]), float(centroids[i][1])
        if predicted_centroid is not None and max_jump_px is not None:
            dist = math.hypot(cx - predicted_centroid[0], cy - predicted_centroid[1])
            if dist > max_jump_px:
                continue
            score = area / (1.0 + 0.02 * dist)
        else:
            score = area
        if score > best_score:
            best_score = score
            best_idx = i

    out = np.zeros_like(closed, dtype=np.uint8)
    if best_idx > 0:
        out[labels == best_idx] = 255
    return out


def extract_mask_geometry(mask: np.ndarray) -> Dict[str, Any]:
    """
    Compute centroid (px & norm), tight bbox [x,y,w,h], principal-axis
    orientation angle (degrees in [-90, 90]), and area directly from binary mask.
    """
    h, w = mask.shape[:2]
    binary = (mask > 0).astype(np.uint8)
    m = cv2.moments(binary)
    area_px = int(round(m["m00"]))

    if area_px <= 0:
        return {
            "area_px": 0,
            "area_pct": 0.0,
            "centroid_px": None,
            "centroid_norm": None,
            "bbox": None,
            "orientation_deg": None,
        }

    cx = float(m["m10"] / m["m00"])
    cy = float(m["m01"] / m["m00"])
    x, y, bw, bh = cv2.boundingRect(binary)

    # Principal axis orientation from second-order central moments
    mu20 = m["mu20"]
    mu02 = m["mu02"]
    mu11 = m["mu11"]
    if abs(mu20 - mu02) < 1e-9 and abs(mu11) < 1e-9:
        angle_deg = 0.0
    else:
        angle_rad = 0.5 * math.atan2(2.0 * mu11, mu20 - mu02)
        angle_deg = math.degrees(angle_rad)

    return {
        "area_px": area_px,
        "area_pct": round(100.0 * area_px / float(h * w), 4),
        "centroid_px": [round(cx, 2), round(cy, 2)],
        "centroid_norm": [round(cx / w, 5), round(cy / h, 5)],
        "bbox": [int(x), int(y), int(bw), int(bh)],
        "orientation_deg": round(angle_deg, 3),
    }


class SegmenterTracker:
    """High-FPS hybrid local segmenter + async VLM grounder."""

    def __init__(
        self,
        grounder: Optional[VisionGrounder] = None,
        keyframe_interval_ms: float = 2000.0,
        lost_grace_frames: int = 2,
    ) -> None:
        self.grounder = grounder or VisionGrounder()
        self.keyframe_interval_ms = keyframe_interval_ms
        self.lost_grace_frames = lost_grace_frames

        self._frame_idx = 0
        self._status = "REACQUIRING"
        self._miss_streak = 0
        self._last_vlm_sync_ms: Optional[float] = None
        self._last_timestamp_ms: Optional[float] = None

        # Appearance model learned from grounded ROI
        self._hsv_hist: Optional[np.ndarray] = None
        self._lab_mean: Optional[np.ndarray] = None
        self._lab_std: Optional[np.ndarray] = None

        # Motion / state
        self._last_centroid: Optional[Tuple[float, float]] = None
        self._velocity: Tuple[float, float] = (0.0, 0.0)
        self._last_bbox: Optional[Tuple[int, int, int, int]] = None
        self._last_mask: Optional[np.ndarray] = None

    def _learn_appearance(self, frame: np.ndarray, bbox_px: Tuple[int, int, int, int]) -> None:
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = bbox_px
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w, x2), min(h, y2)
        if x2 <= x1 + 2 or y2 <= y1 + 2:
            return

        # Focus on inner 50% of bbox to avoid background/skin border contamination
        dx = int((x2 - x1) * 0.25)
        dy = int((y2 - y1) * 0.25)
        ix1, iy1 = x1 + dx, y1 + dy
        ix2, iy2 = max(ix1 + 2, x2 - dx), max(iy1 + 2, y2 - dy)
        patch = frame[iy1:iy2, ix1:ix2]

        hsv_patch = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv_patch], [0, 1], None, [30, 32], [0, 180, 0, 256])
        cv2.normalize(hist, hist, 0, 255, cv2.NORM_MINMAX)
        self._hsv_hist = hist

        lab_patch = cv2.cvtColor(patch, cv2.COLOR_BGR2LAB).astype(np.float32)
        flat_lab = lab_patch.reshape(-1, 3)
        self._lab_mean = np.median(flat_lab, axis=0)
        self._lab_std = np.maximum(np.std(flat_lab, axis=0), np.array([10.0, 8.0, 8.0]))

        self._last_centroid = ((x1 + x2) * 0.5, (y1 + y2) * 0.5)
        self._last_bbox = (x1, y1, x2 - x1, y2 - y1)

    def _apply_grounding(self, frame: np.ndarray, res: GroundingResult) -> None:
        if not res.found or res.bbox_norm is None:
            return
        h, w = frame.shape[:2]
        x1 = int(res.bbox_norm[0] * w)
        y1 = int(res.bbox_norm[1] * h)
        x2 = int(res.bbox_norm[2] * w)
        y2 = int(res.bbox_norm[3] * h)
        self._learn_appearance(frame, (x1, y1, x2, y2))
        self._last_vlm_sync_ms = res.timestamp_ms
        self._miss_streak = 0

    def _segment_local(self, frame: np.ndarray, pred_centroid: Optional[Tuple[float, float]]) -> np.ndarray:
        h, w = frame.shape[:2]
        if self._hsv_hist is None or self._lab_mean is None:
            return np.zeros((h, w), dtype=np.uint8)

        # Restrict search to local ROI when tracking; full frame when reacquiring
        if self._status == "TRACKING" and pred_centroid is not None and self._last_bbox is not None:
            pad = max(80, int(max(self._last_bbox[2], self._last_bbox[3]) * 1.8))
            rx1 = max(0, int(pred_centroid[0] - pad))
            ry1 = max(0, int(pred_centroid[1] - pad))
            rx2 = min(w, int(pred_centroid[0] + pad))
            ry2 = min(h, int(pred_centroid[1] + pad))
        else:
            rx1, ry1, rx2, ry2 = 0, 0, w, h

        roi = frame[ry1:ry2, rx1:rx2]
        hsv_roi = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        backproj = cv2.calcBackProject([hsv_roi], [0, 1], self._hsv_hist, [0, 180, 0, 256], 1)

        lab_roi = cv2.cvtColor(roi, cv2.COLOR_BGR2LAB).astype(np.float32)
        z_dist = np.sqrt(np.sum(((lab_roi - self._lab_mean) / self._lab_std) ** 2, axis=2))
        lab_mask = (z_dist < 2.2).astype(np.uint8) * 255
        bp_mask = (backproj > 60).astype(np.uint8) * 255
        combined_roi = cv2.bitwise_and(lab_mask, bp_mask)

        full_raw = np.zeros((h, w), dtype=np.uint8)
        full_raw[ry1:ry2, rx1:rx2] = combined_roi

        max_jump = None
        if self._status == "TRACKING" and self._last_bbox is not None:
            max_jump = max(120.0, max(self._last_bbox[2], self._last_bbox[3]) * 2.5)

        min_area = max(36, int(0.0004 * h * w))
        return clean_binary_mask(
            full_raw,
            min_area_px=min_area,
            predicted_centroid=pred_centroid if self._status == "TRACKING" else None,
            max_jump_px=max_jump,
        )

    def process_frame(
        self, frame: np.ndarray, timestamp_ms: float, description: str
    ) -> Dict[str, Any]:
        """Process one BGR frame and return spatial metrics + tracking state."""
        t0 = time.perf_counter()

        # 1. Absorb any completed async grounding result
        ground_res = self.grounder.pop_latest_result()
        if ground_res is not None:
            self._apply_grounding(frame, ground_res)

        # 2.Bootstrap first frame synchronously only if no model exists yet (once),
        #    otherwise trigger non-blocking async grounding periodically or on loss.
        if self._hsv_hist is None and self._frame_idx == 0:
            init_res = self.grounder.ground_sync(frame, timestamp_ms, description)
            self._apply_grounding(frame, init_res)
        else:
            age = (
                float("inf")
                if self._last_vlm_sync_ms is None
                else (timestamp_ms - self._last_vlm_sync_ms)
            )
            if self._status != "TRACKING" or age >= self.keyframe_interval_ms:
                self.grounder.request_grounding(frame, timestamp_ms, description)

        # 3. Predict centroid using constant-velocity model
        dt_s = (
            max(1e-3, (timestamp_ms - self._last_timestamp_ms) / 1000.0)
            if self._last_timestamp_ms is not None
            else 0.033
        )
        pred_centroid = None
        if self._last_centroid is not None:
            pred_centroid = (
                self._last_centroid[0] + self._velocity[0] * dt_s,
                self._last_centroid[1] + self._velocity[1] * dt_s,
            )

        # 4. Fast local segmentation & mask geometry
        mask = self._segment_local(frame, pred_centroid)
        geom = extract_mask_geometry(mask)

        if geom["area_px"] > 0 and geom["centroid_px"] is not None:
            cx, cy = geom["centroid_px"]
            if self._last_centroid is not None and self._status == "TRACKING":
                vx = (cx - self._last_centroid[0]) / dt_s
                vy = (cy - self._last_centroid[1]) / dt_s
                self._velocity = (0.6 * self._velocity[0] + 0.4 * vx, 0.6 * self._velocity[1] + 0.4 * vy)
            else:
                self._velocity = (0.0, 0.0)
            self._last_centroid = (cx, cy)
            self._last_bbox = tuple(geom["bbox"])  # type: ignore[arg-type]
            self._status = "TRACKING"
            self._miss_streak = 0
        else:
            self._miss_streak += 1
            self._velocity = (0.0, 0.0)
            self._status = "REACQUIRING" if self._miss_streak <= self.lost_grace_frames else "LOST"
            self.grounder.request_grounding(frame, timestamp_ms, description, min_interval_s=0.15)

        self._last_mask = mask
        elapsed_ms = max(0.05, (time.perf_counter() - t0) * 1000.0)
        fps_instant = round(1000.0 / elapsed_ms, 2)
        vlm_age_ms = (
            round(timestamp_ms - self._last_vlm_sync_ms, 2)
            if self._last_vlm_sync_ms is not None
            else None
        )

        record = {
            "frame_idx": self._frame_idx,
            "timestamp_ms": round(float(timestamp_ms), 2),
            "status": self._status,
            "centroid_px": geom["centroid_px"],
            "centroid_norm": geom["centroid_norm"],
            "bbox": geom["bbox"],
            "orientation_deg": geom["orientation_deg"],
            "area_px": geom["area_px"],
            "area_pct": geom["area_pct"],
            "fps_instant": fps_instant,
            "vlm_sync_age_ms": vlm_age_ms,
        }
        self._frame_idx += 1
        self._last_timestamp_ms = timestamp_ms
        return record

    @property
    def last_mask(self) -> Optional[np.ndarray]:
        return self._last_mask


def draw_overlay(
    frame: np.ndarray, result: Dict[str, Any], mask: Optional[np.ndarray]
) -> np.ndarray:
    """Render semi-transparent mask, contour, centroid crosshair, orientation arrow & HUD."""
    vis = frame.copy()
    status = result["status"]
    color = (40, 220, 90) if status == "TRACKING" else ((0, 190, 255) if status == "REACQUIRING" else (60, 60, 240))

    if mask is not None and result["area_px"] > 0:
        overlay = vis.copy()
        overlay[mask > 0] = color
        vis = cv2.addWeighted(overlay, 0.35, vis, 0.65, 0)
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(vis, contours, -1, color, 2)

    if result["bbox"] is not None:
        x, y, w, h = result["bbox"]
        cv2.rectangle(vis, (x, y), (x + w, y + h), color, 1)

    if result["centroid_px"] is not None:
        cx, cy = int(round(result["centroid_px"][0])), int(round(result["centroid_px"][1]))
        cv2.drawMarker(vis, (cx, cy), (255, 255, 255), cv2.MARKER_CROSS, 14, 2)
        if result["orientation_deg"] is not None:
            rad = math.radians(result["orientation_deg"])
            ex = int(round(cx + 38 * math.cos(rad)))
            ey = int(round(cy + 38 * math.sin(rad)))
            cv2.arrowedLine(vis, (cx, cy), (ex, ey), (0, 255, 255), 2, tipLength=0.25)

    hud = f"{status} | FPS: {result['fps_instant']:.1f} | Area: {result['area_px']}px"
    cv2.rectangle(vis, (8, 8), (430, 38), (15, 15, 20), -1)
    cv2.putText(vis, hud, (16, 29), cv2.FONT_HERSHEY_SIMPLEX, 0.55, color, 2, cv2.LINE_AA)
    return vis
