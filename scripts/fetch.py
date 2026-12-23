"""NightSignal v2.0 asynchronous multi-source fetcher.

Collects primary overseas signals from:
- Curated RSS/Atom feeds (feeds.yaml)
- Hacker News Algolia API (dual channel: top stories + AI targeted + substantive comments)
- Lobste.rs JSON endpoints (ai, practices, hottest + comments)
- GitHub Search API (recent breakout AI application repos + cleaned README.md)
- Optional plugins (disabled by default)
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import calendar
import html
import importlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import feedparser
import httpx
import yaml
from bs4 import BeautifulSoup

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = Path(__file__).resolve().parent.parent


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def clean_html_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "lxml")
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def clean_github_readme(md: str) -> str:
    """Strip badge clutter, HTML shield tables, and sponsor walls while keeping prose and code."""
    if not md:
        return ""
    # Protect fenced code blocks during regex cleanup
    fences: list[str] = []

    def _stash(match: re.Match[str]) -> str:
        fences.append(match.group(0))
        return f"__NS_FENCE_{len(fences) - 1}__"

    text = re.sub(r"(?ms)^```[^\n]*\n.*?^```[ \t]*$", _stash, md)

    # Remove linked image badges: [![alt](img)](url) and bare badge images ![alt](shields...)
    text = re.sub(r"\[!\[[^\]]*\]\([^)]+\)\]\([^)]+\)", "", text)
    text = re.sub(
        r"!\[[^\]]*\]\([^)]*(?:shields\.io|badge|travis-ci|circleci|codecov|coveralls|github\.com/[^)]*/workflows|star-history)[^)]*\)",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # Remove HTML img / badge / centered badge blocks
    text = re.sub(r"<img\b[^>]*>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"<picture\b[^>]*>.*?</picture>", "", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"</?(?:p|div|span|center|a|br|hr)\b[^>]*>", "\n", text, flags=re.IGNORECASE)
    # Drop sponsor/star-history sections at the tail
    text = re.sub(
        r"(?ims)^##+\s*(?:sponsors?|star\s+history|contributors?|license|acknowledg(?:e)?ments?)\b.*?(?=^##+\s|\Z)",
        "",
        text,
    )
    # Collapse excess blank lines
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    for idx, block in enumerate(fences):
        text = text.replace(f"__NS_FENCE_{idx}__", block)
    return text


def get_github_token_silently() -> str | None:
    """Read GITHUB_TOKEN from env or `gh auth token` without ever printing or storing it."""
    env_tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if env_tok:
        return env_tok
    try:
        res = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=8,
            check=False,
        )
        tok = (res.stdout or "").strip()
        return tok if tok else None
    except Exception:
        return None


def parse_entry_timestamp(entry: Any) -> float:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        val = entry.get(key)
        if val:
            try:
                return float(calendar.timegm(val))
            except Exception:
                continue
    return 0.0


async def fetch_rss_feed(
    feed_cfg: dict[str, Any],
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    since_ts: float,
    cognition_since_ts: float,
    timeout: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    fid = feed_cfg["id"]
    name = feed_cfg["name"]
    url = feed_cfg["url"]
    category = feed_cfg.get("category", "engineering")
    cutoff = cognition_since_ts if category == "cognition" else since_ts

    health: dict[str, Any] = {
        "id": fid,
        "name": name,
        "url": url,
        "category": category,
        "status": "ok",
        "http_status": None,
        "total_entries": 0,
        "matched_entries": 0,
        "error": None,
    }
    items: list[dict[str, Any]] = []

    async with sem:
        try:
            resp = await client.get(url, timeout=timeout, follow_redirects=True)
            health["http_status"] = resp.status_code
            if resp.status_code >= 400:
                health["status"] = "error"
                health["error"] = f"HTTP {resp.status_code}"
                return items, health
            raw_bytes = resp.content
        except Exception as exc:
            health["status"] = "error"
            health["error"] = f"{type(exc).__name__}: {exc}"
            return items, health

    parsed = feedparser.parse(raw_bytes)
    entries = parsed.entries or []
    health["total_entries"] = len(entries)
    if not entries and getattr(parsed, "bozo", False):
        health["status"] = "error"
        health["error"] = f"Feed parse error: {getattr(parsed, 'bozo_exception', 'unknown')}"
        return items, health

    for entry in entries[:40]:
        ts = parse_entry_timestamp(entry)
        # Keep entries within window; if feed lacks dates, keep top 3 only
        if ts > 0 and ts < cutoff:
            continue
        if ts == 0 and len(items) >= 3:
            continue
        link = (entry.get("link") or "").strip()
        title = html.unescape((entry.get("title") or "").strip())
        if not link or not title:
            continue

        # Prefer full HTML content over short summary
        content_html = ""
        if entry.get("content"):
            candidates = [c.get("value", "") for c in entry.get("content", []) if isinstance(c, dict)]
            if candidates:
                content_html = max(candidates, key=len)
        summary_html = entry.get("summary") or entry.get("description") or ""
        if len(summary_html) > len(content_html):
            content_html = summary_html

        author = (entry.get("author") or name).strip()
        published_iso = (
            datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
            if ts > 0
            else datetime.now(timezone.utc).isoformat()
        )
        items.append(
            {
                "source_type": "rss",
                "source_id": fid,
                "source_name": name,
                "suggested_category": category,
                "title": title,
                "url": link,
                "author": author,
                "published_at": published_iso,
                "published_ts": ts,
                "raw_html": content_html,
                "raw_markdown": "",
                "hn_points": 0,
                "hn_comments": 0,
                "lobsters_score": 0,
                "github_stars": 0,
                "community_voices": [],
                "discussion_url": "",
            }
        )

    health["matched_entries"] = len(items)
    return items, health


def extract_hn_comments(item_json: dict[str, Any], max_comments: int, min_chars: int) -> list[dict[str, Any]]:
    voices: list[dict[str, Any]] = []
    children = item_json.get("children") or []

    def _collect(nodes: list[dict[str, Any]], depth: int = 0) -> None:
        for node in nodes:
            if len(voices) >= max_comments * 2:
                return
            author = node.get("author") or ""
            raw = node.get("text") or ""
            if not author or not raw:
                continue
            text = clean_html_text(raw)
            if len(text) < min_chars:
                continue
            replies: list[dict[str, str]] = []
            if depth == 0:
                for child in (node.get("children") or [])[:4]:
                    c_author = child.get("author") or ""
                    c_text = clean_html_text(child.get("text") or "")
                    if c_author and len(c_text) >= 100:
                        replies.append({"author": c_author, "text": c_text[:900]})
                        if len(replies) >= 2:
                            break
            voices.append(
                {
                    "platform": "hn",
                    "author": author,
                    "score": len(text) + len(replies) * 200,
                    "text": text[:1500],
                    "replies": replies,
                }
            )
            if depth == 0 and len(voices) < max_comments * 2:
                _collect(node.get("children") or [], depth=1)

    _collect(children, depth=0)
    # Sort by richness and deduplicate by author+prefix
    voices.sort(key=lambda v: v["score"], reverse=True)
    deduped: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for v in voices:
        key = f"{v['author']}:{v['text'][:60]}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(v)
        if len(deduped) >= max_comments:
            break
    return deduped


async def fetch_hn_algolia(
    cfg: dict[str, Any],
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    hn_since_ts: float,
    timeout: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    health: dict[str, Any] = {
        "id": "hn_algolia",
        "name": "Hacker News (Algolia Dual-Channel)",
        "status": "ok",
        "matched_entries": 0,
        "enriched_items": 0,
        "errors": [],
    }
    if not cfg.get("enabled", True):
        health["status"] = "disabled"
        return [], health

    hits_by_id: dict[str, dict[str, Any]] = {}
    since_int = int(hn_since_ts)

    async def _query(params: dict[str, Any], label: str) -> None:
        async with sem:
            try:
                resp = await client.get(
                    "https://hn.algolia.com/api/v1/search",
                    params=params,
                    timeout=timeout,
                )
                if resp.status_code >= 400:
                    health["errors"].append(f"{label}: HTTP {resp.status_code}")
                    return
                data = resp.json()
                for hit in data.get("hits", []):
                    oid = str(hit.get("objectID") or "")
                    if not oid:
                        continue
                    prev = hits_by_id.get(oid)
                    if not prev or (hit.get("points") or 0) > (prev.get("points") or 0):
                        hits_by_id[oid] = hit
            except Exception as exc:
                health["errors"].append(f"{label}: {type(exc).__name__}")

    tasks = []
    # Channel 1: high-score stories
    top_cfg = cfg.get("top_stories", {})
    tasks.append(
        _query(
            {
                "tags": "story",
                "numericFilters": f"created_at_i>{since_int},points>{top_cfg.get('min_points', 80)}",
                "hitsPerPage": top_cfg.get("hits_per_page", 50),
            },
            "top_stories",
        )
    )
    # Channel 2: AI targeted queries
    ai_cfg = cfg.get("ai_targeted", {})
    ai_min_pts = ai_cfg.get("min_points", 35)
    ai_min_cmt = ai_cfg.get("min_comments", 12)
    for q in ai_cfg.get("queries", []):
        tasks.append(
            _query(
                {
                    "query": q,
                    "tags": "story",
                    "numericFilters": f"created_at_i>{since_int},points>{ai_min_pts},num_comments>{ai_min_cmt}",
                    "hitsPerPage": ai_cfg.get("hits_per_page", 25),
                },
                f"q:{q}",
            )
        )

    await asyncio.gather(*tasks)

    # Sort by engagement and enrich top N items with substantive comments
    sorted_hits = sorted(
        hits_by_id.values(),
        key=lambda h: (h.get("points") or 0) + (h.get("num_comments") or 0) * 1.5,
        reverse=True,
    )[: cfg.get("max_items_to_enrich", 60)]

    max_comments = cfg.get("max_comments_per_item", 10)
    min_chars = cfg.get("min_comment_chars", 150)

    async def _enrich(hit: dict[str, Any]) -> dict[str, Any] | None:
        oid = str(hit.get("objectID") or "")
        title = html.unescape((hit.get("title") or "").strip())
        if not title:
            return None
        hn_url = f"https://news.ycombinator.com/item?id={oid}"
        target_url = (hit.get("url") or "").strip() or hn_url
        story_text = clean_html_text(hit.get("story_text") or "")
        voices: list[dict[str, Any]] = []

        async with sem:
            try:
                r = await client.get(f"https://hn.algolia.com/api/v1/items/{oid}", timeout=timeout)
                if r.status_code == 200:
                    detail = r.json()
                    if not story_text and detail.get("text"):
                        story_text = clean_html_text(detail.get("text") or "")
                    voices = extract_hn_comments(detail, max_comments=max_comments, min_chars=min_chars)
            except Exception:
                pass

        # Guess rough initial category
        tl = title.lower()
        if tl.startswith("show hn") or "github.com/" in target_url.lower():
            cat = "builders"
        elif any(k in tl for k in ("prompt", "workflow", "claude", "cursor", "mcp", "skill")):
            cat = "playbooks"
        else:
            cat = "engineering"

        created_ts = float(hit.get("created_at_i") or 0)
        return {
            "source_type": "hn",
            "source_id": "hn_algolia",
            "source_name": "Hacker News",
            "suggested_category": cat,
            "title": title,
            "url": target_url,
            "author": (hit.get("author") or "HN User").strip(),
            "published_at": datetime.fromtimestamp(created_ts, tz=timezone.utc).isoformat()
            if created_ts
            else datetime.now(timezone.utc).isoformat(),
            "published_ts": created_ts,
            "raw_html": "",
            "raw_markdown": story_text,
            "hn_points": int(hit.get("points") or 0),
            "hn_comments": int(hit.get("num_comments") or 0),
            "lobsters_score": 0,
            "github_stars": 0,
            "community_voices": voices,
            "discussion_url": hn_url,
            "is_self_post": target_url == hn_url,
        }

    enriched = await asyncio.gather(*(_enrich(h) for h in sorted_hits))
    items = [it for it in enriched if it is not None]
    health["matched_entries"] = len(items)
    health["enriched_items"] = sum(1 for it in items if it["community_voices"])
    return items, health


async def fetch_lobsters(
    cfg: dict[str, Any],
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    since_ts: float,
    timeout: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    health: dict[str, Any] = {
        "id": "lobsters_json",
        "name": "Lobste.rs JSON",
        "status": "ok",
        "matched_entries": 0,
        "enriched_items": 0,
        "errors": [],
    }
    if not cfg.get("enabled", True):
        health["status"] = "disabled"
        return [], health

    stories_by_id: dict[str, dict[str, Any]] = {}
    min_score = cfg.get("min_score", 12)

    for ep in cfg.get("endpoints", []):
        async with sem:
            try:
                r = await client.get(ep, timeout=timeout, follow_redirects=True)
                if r.status_code >= 400:
                    health["errors"].append(f"{ep}: HTTP {r.status_code}")
                    continue
                for st in r.json():
                    sid = st.get("short_id")
                    if not sid:
                        continue
                    score = int(st.get("score") or 0)
                    if score < min_score:
                        continue
                    created_str = st.get("created_at") or ""
                    ts = 0.0
                    if created_str:
                        try:
                            ts = datetime.fromisoformat(created_str.replace("Z", "+00:00")).timestamp()
                        except Exception:
                            ts = 0.0
                    if ts > 0 and ts < since_ts:
                        continue
                    st["_ts"] = ts
                    stories_by_id[sid] = st
            except Exception as exc:
                health["errors"].append(f"{ep}: {type(exc).__name__}")
        await asyncio.sleep(0.2)

    selected = sorted(
        stories_by_id.values(),
        key=lambda s: int(s.get("score") or 0) + int(s.get("comment_count") or 0),
        reverse=True,
    )[: cfg.get("max_items_to_enrich", 25)]

    items: list[dict[str, Any]] = []
    max_comments = cfg.get("max_comments_per_item", 8)
    min_chars = cfg.get("min_comment_chars", 140)

    for st in selected:
        short_url = (st.get("comments_url") or st.get("short_id_url") or "").strip()
        target_url = (st.get("url") or "").strip() or short_url
        voices: list[dict[str, Any]] = []
        if short_url and int(st.get("comment_count") or 0) > 0:
            json_url = f"{short_url.rstrip('/')}.json"
            try:
                r = await client.get(json_url, timeout=timeout, follow_redirects=True)
                if r.status_code == 200:
                    detail = r.json()
                    raw_comments = detail.get("comments") or []
                    for c in raw_comments:
                        txt = clean_html_text(c.get("comment") or c.get("comment_plain") or "")
                        if len(txt) < min_chars:
                            continue
                        voices.append(
                            {
                                "platform": "lobsters",
                                "author": c.get("commenting_user") or "lobsters_user",
                                "score": int(c.get("score") or 0),
                                "text": txt[:1400],
                                "replies": [],
                            }
                        )
                    voices.sort(key=lambda v: (v["score"], len(v["text"])), reverse=True)
                    voices = voices[:max_comments]
            except Exception:
                pass
            await asyncio.sleep(0.25)

        tags = [t.lower() for t in (st.get("tags") or [])]
        cat = "engineering"
        if "practices" in tags or "culture" in tags:
            cat = "cognition"
        elif "ai" in tags and "show" in tags:
            cat = "builders"

        ts = float(st.get("_ts") or 0)
        items.append(
            {
                "source_type": "lobsters",
                "source_id": "lobsters_json",
                "source_name": "Lobste.rs",
                "suggested_category": cat,
                "title": html.unescape((st.get("title") or "").strip()),
                "url": target_url,
                "author": (st.get("submitter_user") or "lobsters").strip(),
                "published_at": datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
                if ts
                else datetime.now(timezone.utc).isoformat(),
                "published_ts": ts,
                "raw_html": "",
                "raw_markdown": clean_html_text(st.get("description") or ""),
                "hn_points": 0,
                "hn_comments": 0,
                "lobsters_score": int(st.get("score") or 0),
                "github_stars": 0,
                "community_voices": voices,
                "discussion_url": short_url,
                "is_self_post": target_url == short_url,
            }
        )

    health["matched_entries"] = len(items)
    health["enriched_items"] = sum(1 for it in items if it["community_voices"])
    return items, health


async def fetch_github_search(
    cfg: dict[str, Any],
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    github_days: int,
    timeout: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    health: dict[str, Any] = {
        "id": "github_search",
        "name": "GitHub Breakout AI Repos",
        "status": "ok",
        "authenticated": False,
        "matched_entries": 0,
        "errors": [],
    }
    if not cfg.get("enabled", True):
        health["status"] = "disabled"
        return [], health

    token = get_github_token_silently()
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
        health["authenticated"] = True

    since_date = (datetime.now(timezone.utc) - timedelta(days=github_days)).strftime("%Y-%m-%d")
    min_stars = int(cfg.get("min_stars", 90))
    per_query = int(cfg.get("per_query_limit", 12))
    repos_by_full: dict[str, dict[str, Any]] = {}

    for q_expr in cfg.get("queries", []):
        q = f"{q_expr} created:>={since_date} stars:>={min_stars} fork:false"
        async with sem:
            try:
                r = await client.get(
                    "https://api.github.com/search/repositories",
                    params={"q": q, "sort": "stars", "order": "desc", "per_page": per_query},
                    headers=headers,
                    timeout=timeout,
                )
                if r.status_code >= 400:
                    health["errors"].append(f"search HTTP {r.status_code}")
                    continue
                for repo in r.json().get("items", []):
                    full_name = repo.get("full_name")
                    if full_name:
                        repos_by_full[full_name] = repo
            except Exception as exc:
                health["errors"].append(f"search {type(exc).__name__}")

    top_repos = sorted(
        repos_by_full.values(),
        key=lambda r: int(r.get("stargazers_count") or 0),
        reverse=True,
    )[: int(cfg.get("max_total_repos", 25))]

    async def _fetch_readme(repo: dict[str, Any]) -> dict[str, Any] | None:
        full_name = repo["full_name"]
        readme_md = ""
        async with sem:
            try:
                r = await client.get(
                    f"https://api.github.com/repos/{full_name}/readme",
                    headers=headers,
                    timeout=timeout,
                )
                if r.status_code == 200:
                    payload = r.json()
                    content_b64 = payload.get("content") or ""
                    if content_b64:
                        readme_md = base64.b64decode(content_b64).decode("utf-8", errors="replace")
            except Exception:
                pass
        cleaned = clean_github_readme(readme_md)
        desc = (repo.get("description") or "").strip()
        topics = ", ".join(repo.get("topics") or [])
        header_meta = f"Repository: {full_name}\nStars: {repo.get('stargazers_count', 0)} | Language: {repo.get('language') or 'Unknown'} | Topics: {topics}\nDescription: {desc}\n\n"
        combined_md = header_meta + cleaned

        created_str = repo.get("created_at") or ""
        ts = 0.0
        if created_str:
            try:
                ts = datetime.fromisoformat(created_str.replace("Z", "+00:00")).timestamp()
            except Exception:
                ts = 0.0
        return {
            "source_type": "github",
            "source_id": "github_search",
            "source_name": "GitHub",
            "suggested_category": "builders",
            "title": f"{full_name}: {desc}" if desc else full_name,
            "url": repo.get("html_url") or f"https://github.com/{full_name}",
            "author": (repo.get("owner") or {}).get("login") or full_name.split("/")[0],
            "published_at": created_str or datetime.now(timezone.utc).isoformat(),
            "published_ts": ts,
            "raw_html": "",
            "raw_markdown": combined_md,
            "hn_points": 0,
            "hn_comments": 0,
            "lobsters_score": 0,
            "github_stars": int(repo.get("stargazers_count") or 0),
            "community_voices": [],
            "discussion_url": "",
            "is_github_repo": True,
        }

    results = await asyncio.gather(*(_fetch_readme(repo) for repo in top_repos))
    items = [it for it in results if it is not None]
    health["matched_entries"] = len(items)
    return items, health


async def run_plugins(
    plugins_cfg: dict[str, Any],
    since_ts: float,
    client: httpx.AsyncClient,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    items: list[dict[str, Any]] = []
    health_list: list[dict[str, Any]] = []
    for name, pcfg in (plugins_cfg or {}).items():
        if not isinstance(pcfg, dict) or not pcfg.get("enabled", False):
            health_list.append({"id": name, "status": "disabled", "matched_entries": 0})
            continue
        mod_path = pcfg.get("module")
        try:
            mod = importlib.import_module(mod_path)
            fetched = await mod.fetch_items(pcfg, since_ts, client)
            items.extend(fetched)
            health_list.append({"id": name, "status": "ok", "matched_entries": len(fetched)})
        except Exception as exc:
            health_list.append({"id": name, "status": "error", "error": str(exc), "matched_entries": 0})
    return items, health_list


async def main_async(args: argparse.Namespace) -> int:
    cfg_path = Path(args.config)
    if not cfg_path.is_absolute():
        cfg_path = ROOT_DIR / cfg_path
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))

    settings = cfg.get("settings", {})
    ua = settings.get("user_agent", "NightSignalBot/2.0")
    timeout = float(settings.get("timeout_seconds", 15))
    max_conc = int(settings.get("max_concurrency", 8))

    now = time.time()
    since_ts = now - args.hours * 3600
    hn_since_ts = now - args.hn_hours * 3600
    cognition_since_ts = now - max(args.hours, args.cognition_hours) * 3600

    sem = asyncio.Semaphore(max_conc)
    headers = {
        "User-Agent": ua,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, application/json, text/xml;q=0.9, */*;q=0.8",
    }

    async with httpx.AsyncClient(headers=headers, http2=False, follow_redirects=True) as client:
        rss_feeds = [f for f in cfg.get("rss_feeds", []) if f.get("enabled", True)]
        rss_tasks = [
            fetch_rss_feed(f, client, sem, since_ts, cognition_since_ts, timeout) for f in rss_feeds
        ]
        rss_results = await asyncio.gather(*rss_tasks)

        hn_items, hn_health = await fetch_hn_algolia(
            cfg.get("hn_algolia", {}), client, sem, hn_since_ts, timeout
        )
        lob_items, lob_health = await fetch_lobsters(
            cfg.get("lobsters_json", {}), client, sem, hn_since_ts, timeout
        )
        gh_items, gh_health = await fetch_github_search(
            cfg.get("github_search", {}), client, sem, args.github_days, timeout
        )
        plugin_items, plugin_health = await run_plugins(cfg.get("plugins", {}), since_ts, client)

    all_items: list[dict[str, Any]] = []
    rss_health: list[dict[str, Any]] = []
    for f_items, f_health in rss_results:
        all_items.extend(f_items)
        rss_health.append(f_health)

    all_items.extend(hn_items)
    all_items.extend(lob_items)
    all_items.extend(gh_items)
    all_items.extend(plugin_items)

    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = ROOT_DIR / out_path

    payload = {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "window": {
            "hours": args.hours,
            "hn_hours": args.hn_hours,
            "cognition_hours": max(args.hours, args.cognition_hours),
            "github_days": args.github_days,
        },
        "health": {
            "rss": rss_health,
            "hn_algolia": hn_health,
            "lobsters_json": lob_health,
            "github_search": gh_health,
            "plugins": plugin_health,
        },
        "items": all_items,
    }
    atomic_write_json(out_path, payload)

    # Print clear health summary
    ok_rss = [h for h in rss_health if h["status"] == "ok"]
    err_rss = [h for h in rss_health if h["status"] != "ok"]
    print(f"\n=== NightSignal Fetch Health Report ===")
    print(f"RSS/Atom feeds: {len(ok_rss)}/{len(rss_health)} reachable, {sum(h['matched_entries'] for h in ok_rss)} items in window")
    for h in rss_health:
        mark = "OK " if h["status"] == "ok" else "ERR"
        extra = f" ({h['error']})" if h.get("error") else f" (entries={h['total_entries']}, matched={h['matched_entries']})"
        print(f"  [{mark}] {h['id']:<22} [{h['category']:<11}] {h['name']}{extra}")
    print(f"HN Algolia   : {hn_health['matched_entries']} items (enriched comments: {hn_health['enriched_items']})")
    print(f"Lobste.rs    : {lob_health['matched_entries']} items (enriched comments: {lob_health['enriched_items']})")
    print(f"GitHub Search: {gh_health['matched_entries']} repos (auth={gh_health.get('authenticated')})")
    print(f"Total raw items written -> {out_path} ({len(all_items)} items)")
    if err_rss:
        print(f"[WARN] {len(err_rss)} RSS feed(s) failed; inspect stderr or replace dead feeds.", file=sys.stderr)
        for h in err_rss:
            print(f"  FAILED FEED: {h['id']} -> {h['url']} | {h['error']}", file=sys.stderr)
    return 0


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="NightSignal async multi-source fetcher")
    p.add_argument("--config", default="feeds.yaml", help="Path to feeds.yaml")
    p.add_argument("--hours", type=int, default=48, help="Lookback hours for RSS feeds")
    p.add_argument("--hn-hours", type=int, default=48, help="Lookback hours for HN & Lobste.rs")
    p.add_argument(
        "--cognition-hours",
        type=int,
        default=720,
        help="Minimum lookback hours for slow-publishing cognition blogs (default 720h = 30d)",
    )
    p.add_argument("--github-days", type=int, default=21, help="Lookback days for GitHub breakout repos")
    p.add_argument("--out", default="data/workspace/raw_sources.json", help="Output raw JSON path")
    return p.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async(parse_args())))
