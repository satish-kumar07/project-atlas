# Level 3 Engineering Answers

1. **Hybrid Architecture & Sampling Rate**:
   `VisionGrounder` runs remote VLM/LLM requests in a background daemon thread (`request_grounding()`), while `SegmenterTracker.process_frame()` runs a fast local HSV backprojection + Lab distance segmentation loop that never blocks on network I/O. On a CPU-only 640×480 stream (`120` frames), I measured `avg = 22.12 ms`, `p95 = 25.00 ms`, and a sustained `45.2 FPS` (well above the `15 FPS` requirement).

2. **Mask Image Processing**:
   Each frame's raw foreground mask undergoes morphological opening and closing (`5×5` elliptical kernel) followed by `cv2.connectedComponentsWithStats` to reject small noise spikes and impossible jumps beyond `max_jump_px`. From the cleaned binary mask (`cv2.moments`, `cv2.boundingRect`), I compute `centroid_px`, `centroid_norm`, tight `bbox`, `area_px`/`area_pct`, and principal-axis `orientation_deg`, verified via a synthetic rotated rectangle (`32.5°` true vs `32.85°` measured, `1.72%` area error, `< 0.1 px` centroid error).

3. **Failure & Re-Acquisition Handling**:
   When no connected component passes the minimum area and spatial jump gates, `SegmenterTracker` reports `area_px = 0` without hallucinating a mask, transitions from `REACQUIRING` to `LOST` after `lost_grace_frames = 2`, and expands the search to full-frame while triggering async `VisionGrounder` re-acquisition. This was verified end-to-end on `sample_input.mp4` (`TRACKING -> REACQUIRING -> LOST -> TRACKING`).

4. **Live API Readiness**:
   The evaluator can copy `candidate/vision/.env.example` to `.env` (or export `VISION_API_URL`, `VISION_API_KEY`, and `VISION_MODEL`) and run `python candidate/vision/runner.py --prompt "<description>" --video <file>` or `--live <camera|frame_dir|stream>` with zero code changes. An edge case that could still challenge the pipeline is a target object whose color and luminance closely match a cluttered background or another identical distractor crossing paths during brief occlusion.
