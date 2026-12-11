"""
Async Plain-English Vision Grounder (Level 3).

Supports:
  1. Live VLM/LLM API (OpenAI-compatible chat/completions or Gemini REST)
     configured purely via environment variables / .env:
       VISION_API_URL, VISION_API_KEY, VISION_MODEL
  2. Offline/mock grounding mode (used when --offline is passed or VISION_API_KEY
     is unset) that parses color/shape hints from plain-English prompts.

All network/VLM calls run in a background daemon thread so the per-frame
segmentation loop never blocks.
"""

from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import cv2
import numpy as np


def load_dotenv(dotenv_path: Optional[Path] = None) -> None:
    """Minimal zero-dependency .env loader."""
    candidates = [dotenv_path] if dotenv_path else [
        Path(__file__).resolve().parent / ".env",
        Path.cwd() / ".env",
    ]
    for path in candidates:
        if path and path.is_file():
            for raw in path.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
            break


@dataclass
class GroundingResult:
    found: bool
    bbox_norm: Optional[Tuple[float, float, float, float]]  # (x1, y1, x2, y2) in [0, 1]
    label: str
    confidence: float
    timestamp_ms: float
    source: str
    color_hint: Optional[str] = None


# Simple HSV ranges for offline/mock prompt parsing
_COLOR_HSV_RANGES = {
    "red": [((0, 135, 65), (7, 255, 255)), ((170, 135, 65), (180, 255, 255))],
    "orange": [((10, 120, 75), (24, 255, 255))],
    "yellow": [((22, 90, 80), (36, 255, 255))],
    "green": [((36, 60, 50), (85, 255, 255))],
    "cyan": [((85, 70, 60), (105, 255, 255))],
    "blue": [((100, 80, 50), (132, 255, 255))],
    "purple": [((130, 60, 50), (165, 255, 255))],
}


class VisionGrounder:
    """Non-blocking async plain-English object grounder."""

    def __init__(
        self,
        offline: Optional[bool] = None,
        api_url: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout_s: float = 12.0,
    ) -> None:
        load_dotenv()
        self.api_url = api_url or os.environ.get("VISION_API_URL", "").strip()
        self.api_key = api_key or os.environ.get("VISION_API_KEY", "").strip()
        self.model = model or os.environ.get("VISION_MODEL", "gpt-4o-mini").strip()
        self.timeout_s = timeout_s
        if offline is None:
            self.offline = not bool(self.api_key and self.api_url)
        else:
            self.offline = offline

        self._lock = threading.Lock()
        self._in_flight = False
        self._latest_result: Optional[GroundingResult] = None
        self._last_request_wall = 0.0

    def is_busy(self) -> bool:
        with self._lock:
            return self._in_flight

    def pop_latest_result(self) -> Optional[GroundingResult]:
        with self._lock:
            res = self._latest_result
            self._latest_result = None
            return res

    def request_grounding(
        self,
        frame: np.ndarray,
        timestamp_ms: float,
        description: str,
        min_interval_s: float = 0.4,
    ) -> bool:
        """Schedule async grounding in a background thread. Never blocks."""
        now = time.perf_counter()
        with self._lock:
            if self._in_flight or (now - self._last_request_wall) < min_interval_s:
                return False
            self._in_flight = True
            self._last_request_wall = now

        frame_copy = frame.copy()
        thread = threading.Thread(
            target=self._worker,
            args=(frame_copy, timestamp_ms, description),
            daemon=True,
        )
        thread.start()
        return True

    def ground_sync(
        self, frame: np.ndarray, timestamp_ms: float, description: str
    ) -> GroundingResult:
        """Synchronous helper for unit tests or initial frame if desired."""
        if self.offline:
            return self._ground_offline(frame, timestamp_ms, description)
        return self._ground_remote(frame, timestamp_ms, description)

    def _worker(
        self, frame: np.ndarray, timestamp_ms: float, description: str
    ) -> None:
        try:
            res = (
                self._ground_offline(frame, timestamp_ms, description)
                if self.offline
                else self._ground_remote(frame, timestamp_ms, description)
            )
        except Exception:
            res = GroundingResult(
                found=False,
                bbox_norm=None,
                label=description,
                confidence=0.0,
                timestamp_ms=timestamp_ms,
                source="error",
            )
        with self._lock:
            self._latest_result = res
            self._in_flight = False

    def _ground_offline(
        self, frame: np.ndarray, timestamp_ms: float, description: str
    ) -> GroundingResult:
        """
        Offline/mock plain-English grounding:
        Parses color/location cues from description, otherwise picks the most
        salient non-background connected component.
        """
        h, w = frame.shape[:2]
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        desc_lower = description.lower()

        matched_color = None
        mask = np.zeros((h, w), dtype=np.uint8)
        for cname, ranges in _COLOR_HSV_RANGES.items():
            if cname in desc_lower:
                matched_color = cname
                for lo, hi in ranges:
                    mask = cv2.bitwise_or(mask, cv2.inRange(hsv, np.array(lo), np.array(hi)))
                break

        if matched_color is None:
            # Saliency fallback: foreground saturation/edge energy vs median border
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            bg_val = float(np.median(gray))
            diff = np.abs(gray.astype(np.float32) - bg_val)
            mask = (diff > 28).astype(np.uint8) * 255

        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

        num_labels, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
        best_idx = -1
        best_score = -1.0
        min_area = max(36, int(0.0005 * h * w))

        for i in range(1, num_labels):
            area = float(stats[i, cv2.CC_STAT_AREA])
            if area < min_area:
                continue
            cx, _ = centroids[i]
            score = area
            if "left" in desc_lower and cx < w * 0.5:
                score *= 1.5
            elif "right" in desc_lower and cx > w * 0.5:
                score *= 1.5
            if score > best_score:
                best_score = score
                best_idx = i

        if best_idx < 0:
            return GroundingResult(
                found=False,
                bbox_norm=None,
                label=description,
                confidence=0.0,
                timestamp_ms=timestamp_ms,
                source="offline",
                color_hint=matched_color,
            )

        x = int(stats[best_idx, cv2.CC_STAT_LEFT])
        y = int(stats[best_idx, cv2.CC_STAT_TOP])
        bw = int(stats[best_idx, cv2.CC_STAT_WIDTH])
        bh = int(stats[best_idx, cv2.CC_STAT_HEIGHT])
        return GroundingResult(
            found=True,
            bbox_norm=(x / w, y / h, (x + bw) / w, (y + bh) / h),
            label=description,
            confidence=0.9,
            timestamp_ms=timestamp_ms,
            source="offline",
            color_hint=matched_color,
        )

    def _ground_remote(
        self, frame: np.ndarray, timestamp_ms: float, description: str
    ) -> GroundingResult:
        """Calls OpenAI-compatible or Gemini REST VLM endpoint."""
        # Downscale for fast upload while preserving normalized coordinates
        h, w = frame.shape[:2]
        scale = min(1.0, 640.0 / max(h, w))
        send_frame = (
            cv2.resize(frame, (int(w * scale), int(h * scale)))
            if scale < 1.0
            else frame
        )
        ok, buf = cv2.imencode(".jpg", send_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if not ok:
            raise RuntimeError("Failed to encode frame for VLM grounding")
        b64 = base64.b64encode(buf.tobytes()).decode("ascii")

        prompt = (
            f'Locate the object described as: "{description}". '
            'Return ONLY valid JSON: {"found": true/false, "bbox_norm": [x1, y1, x2, y2], "confidence": 0.0-1.0} '
            "with normalized [0,1] coordinates (x1<x2, y1<y2). If absent, set found=false and bbox_norm=null."
        )

        is_gemini = "generativelanguage.googleapis.com" in self.api_url
        if is_gemini:
            url = self.api_url
            if "key=" not in url:
                sep = "&" if "?" in url else "?"
                url = f"{url}{sep}key={self.api_key}"
            payload: Dict[str, Any] = {
                "contents": [{
                    "parts": [
                        {"text": prompt},
                        {"inline_data": {"mime_type": "image/jpeg", "data": b64}},
                    ]
                }],
                "generationConfig": {"temperature": 0.0},
            }
            headers = {"Content-Type": "application/json"}
        else:
            url = self.api_url
            payload = {
                "model": self.model,
                "temperature": 0.0,
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                    ],
                }],
            }
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            }

        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            raw = json.loads(resp.read().decode("utf-8"))

        if is_gemini:
            text = raw["candidates"][0]["content"]["parts"][0]["text"]
        else:
            text = raw["choices"][0]["message"]["content"]

        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return GroundingResult(False, None, description, 0.0, timestamp_ms, "remote")
        parsed = json.loads(match.group(0))
        found = bool(parsed.get("found", False))
        bbox = parsed.get("bbox_norm")
        if found and isinstance(bbox, list) and len(bbox) == 4:
            x1, y1, x2, y2 = [float(np.clip(v, 0.0, 1.0)) for v in bbox]
            if x2 > x1 and y2 > y1:
                return GroundingResult(
                    found=True,
                    bbox_norm=(x1, y1, x2, y2),
                    label=description,
                    confidence=float(parsed.get("confidence", 0.8)),
                    timestamp_ms=timestamp_ms,
                    source="remote",
                )
        return GroundingResult(False, None, description, 0.0, timestamp_ms, "remote")
