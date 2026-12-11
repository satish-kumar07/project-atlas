# Level 3 — Live Prompt-Driven Object Segmentation & Localization

Modular CPU-only computer vision pipeline supporting both **video files** (`--video`) and **live frame-by-frame streams** (`--live`) through `SegmenterTracker.process_frame(frame, timestamp_ms, description)`.

## Files
- `grounder.py` — Non-blocking async `VisionGrounder` (OpenAI-compatible or Gemini REST via `.env` / env vars + offline/mock mode).
- `segmenter_tracker.py` — High-FPS local HSV/Lab appearance segmentation, morphological open/close, connected-component selection, and direct binary-mask geometry (`centroid_px`, `centroid_norm`, `bbox`, `orientation_deg`, `area_px`, `area_pct`).
- `runner.py` — Unified CLI (`--prompt`, `--video` or `--live`) writing `out/tracks.jsonl` and `out/annotated.mp4`.
- `test_and_benchmark.py` — Synthetic geometry test, absence/re-acquisition video test, and 640×480 CPU FPS benchmark.
- `.env.example` & `requirements.txt` — Env var template and Python dependencies (`numpy`, `opencv-python`).

## Quick Start (< 2 Minutes)
```bash
pip install -r candidate/vision/requirements.txt

# 1. Run verification & CPU FPS benchmark (offline mode)
python candidate/vision/test_and_benchmark.py

# 2. Run on a video file (offline mode or with .env API key)
python candidate/vision/runner.py --prompt "the red object" --video candidate/vision/out/sample_input.mp4 --offline

# 3. Live demo with evaluator API key
cp candidate/vision/.env.example candidate/vision/.env
# Fill VISION_API_URL, VISION_API_KEY, VISION_MODEL in candidate/vision/.env
python candidate/vision/runner.py --prompt "the silver wrench" --live 0 --display
```
