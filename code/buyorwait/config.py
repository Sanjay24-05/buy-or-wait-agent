"""Model choice, prices and call limits. See design doc D3/D10."""
from __future__ import annotations

from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = CODE_DIR.parent
CACHE_DIR = CODE_DIR / "cache"

PROVIDER = "Google Gemini API (free tier)"
AGENT_MODEL: str | None = None   # set in Task 9 Step 6 from the live model list
VISION_MODEL: str | None = None  # set in Task 9 Step 6 from the live model list
PROMPT_VERSION = "v1"

MIN_SECONDS_BETWEEN_CALLS = 4.5  # free-tier throttle
MAX_ATTEMPTS = 5                 # 429/503 retries with exponential backoff

# Paid-tier USD per 1M tokens (input, output), used to report what the run would cost.
PRICES: dict[str, tuple[float, float]] = {}
