"""Optional X (Twitter) adapter plugin skeleton (disabled by default).

To activate this plugin:
1. Supply X_BEARER_TOKEN (or custom RSS/API bridge endpoint) via environment variables.
2. Set `plugins.x_adapter.enabled: true` in feeds.yaml.
"""

from __future__ import annotations

import os
from typing import Any


async def fetch_items(config: dict[str, Any], since_ts: float, client: Any) -> list[dict[str, Any]]:
    """Fetch curated long-form threads/articles from configured X lists."""
    token = os.environ.get("X_BEARER_TOKEN", "").strip()
    if not token:
        return []
    _ = (config, since_ts, client)
    return []
