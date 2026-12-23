"""Optional Reddit OAuth plugin skeleton (disabled by default).

Reddit blocks anonymous scraping with HTTP 403. To activate this plugin:
1. Configure REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET / REDDIT_USER_AGENT via env vars.
2. Set `plugins.reddit_oauth.enabled: true` in feeds.yaml.
"""

from __future__ import annotations

import os
from typing import Any


async def fetch_items(config: dict[str, Any], since_ts: float, client: Any) -> list[dict[str, Any]]:
    """Fetch high-signal posts from configured subreddits using OAuth credentials."""
    client_id = os.environ.get("REDDIT_CLIENT_ID", "").strip()
    client_secret = os.environ.get("REDDIT_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        return []
    # Placeholder for authenticated Reddit API calls when credentials are supplied.
    _ = (config, since_ts, client)
    return []
