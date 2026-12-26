"""NightSignal v2.0 URL normalization, cross-source clustering, full-text backfill & stub filtering.

Reads:
  - data/workspace/raw_sources.json
  - data/state/seen_index.json
Writes:
  - data/workspace/raw/{cid}.json
  - data/workspace/manifest.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
import trafilatura
from bs4 import BeautifulSoup

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = Path(__file__).resolve().parent.parent

TRACKING_PARAMS = {
    "ref",
    "fbclid",
    "gclid",
    "igshid",
    "si",
    "s",
    "source",
    "rss",
    "feature",
    "via",
    "ref_src",
    "ref_url",
}

STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "at", "by", "from",
    "as", "is", "are", "was", "were", "be", "been", "being", "that", "this", "it", "its",
    "how", "why", "what", "when", "where", "who", "your", "my", "our", "we", "you", "i",
    "into", "about", "over", "after", "using", "via", "new", "not", "can", "will", "just",
}

PAYWALL_PATTERNS = re.compile(
    r"(?:please enable javascript|access denied|just a moment\.\.\.|403 forbidden|"
    r"checking your browser|enable cookies|subscribe to continue reading|"
    r"this post is for paid subscribers|already a subscriber\?\s*sign in|"
    r"create a free account to continue)",
    re.IGNORECASE,
)


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def atomic_write_json(path: Path, payload: Any) -> None:
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2))


def canonicalize_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    if not url:
        return ""
    parts = urlsplit(url)
    scheme = "https"
    netloc = parts.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    if netloc.endswith(":80") or netloc.endswith(":443"):
        netloc = netloc.rsplit(":", 1)[0]

    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")

    # Fold GitHub repo subpaths into github.com/{owner}/{repo}
    if netloc == "github.com":
        segs = [s for s in path.split("/") if s]
        if len(segs) >= 2 and segs[0] not in {"topics", "search", "orgs", "sponsors", "explore", "trending"}:
            path = f"/{segs[0]}/{segs[1]}"
            return urlunsplit((scheme, netloc, path, "", ""))

    kept_q = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if not k.lower().startswith("utm_")
        and not k.lower().startswith("mc_")
        and k.lower() not in TRACKING_PARAMS
    ]
    query = urlencode(kept_q, doseq=True)
    return urlunsplit((scheme, netloc, path, query, ""))


def make_cid(canonical_url: str) -> str:
    return hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()[:12]


def normalize_title(title: str) -> str:
    t = html.unescape(title or "").strip()
    t = re.sub(r"^(?:show\s+hn|ask\s+hn|launch\s+hn|tell\s+hn)\s*:\s*", "", t, flags=re.IGNORECASE)
    # Strip trailing site brand suffix like " — Simon Willison's Weblog" or " | Substack"
    t = re.sub(r"\s+(?:—|–|\||::)\s+[^—–|]{2,45}$", "", t)
    t = re.sub(r"\s+\[pdf\]|\s+\[video\]|\s+\(\d{4}\)", "", t, flags=re.IGNORECASE)
    t = re.sub(r"[^a-z0-9\s]", " ", t.lower())
    return re.sub(r"\s+", " ", t).strip()


def title_similarity(t1: str, t2: str) -> tuple[float, float, int]:
    n1 = normalize_title(t1)
    n2 = normalize_title(t2)
    if not n1 or not n2:
        return 0.0, 0.0, 0
    if n1 == n2:
        return 1.0, 1.0, len(n1.split())
    b1 = {n1[i : i + 2] for i in range(len(n1) - 1)} if len(n1) > 1 else {n1}
    b2 = {n2[i : i + 2] for i in range(len(n2) - 1)} if len(n2) > 1 else {n2}
    dice = (2.0 * len(b1 & b2)) / (len(b1) + len(b2)) if (b1 and b2) else 0.0

    w1 = {w for w in n1.split() if len(w) > 2 and w not in STOPWORDS}
    w2 = {w for w in n2.split() if len(w) > 2 and w not in STOPWORDS}
    inter = len(w1 & w2)
    union = len(w1 | w2)
    jacc = inter / union if union else 0.0
    return dice, jacc, inter


def count_effective_words(text: str) -> int:
    stripped = re.sub(r"^@@CODE:c\d+@@\s*$", "", text or "", flags=re.MULTILINE)
    stripped = re.sub(r"```.*?```", " ", stripped, flags=re.DOTALL)
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9'\-]*", stripped)
    return len(words)


def detect_code_lang(tag: Any) -> str:
    classes: list[str] = []
    if tag is not None:
        classes.extend(tag.get("class") or [])
        code_child = tag.find("code")
        if code_child is not None:
            classes.extend(code_child.get("class") or [])
    for cls in classes:
        m = re.match(r"^(?:language|lang|brush)-?([a-zA-Z0-9_+#.-]+)$", str(cls))
        if m:
            return m.group(1).lower()
    return ""


def extract_from_html_with_code_protection(raw_html: str) -> tuple[str, list[dict[str, str]]]:
    """Extract structured markdown from HTML while preserving code blocks as c01, c02..."""
    if not raw_html or len(raw_html.strip()) < 40:
        return "", []

    soup = BeautifulSoup(raw_html, "lxml")
    for junk in soup(["script", "style", "noscript", "svg", "iframe", "form", "button"]):
        junk.decompose()

    code_blocks: list[dict[str, str]] = []
    for pre in soup.find_all("pre"):
        code_text = pre.get_text()
        code_text = code_text.strip("\n")
        if len(code_text.strip()) < 20:
            continue
        bid = f"c{len(code_blocks) + 1:02d}"
        lang = detect_code_lang(pre)
        code_blocks.append({"bid": bid, "type": "code", "lang": lang, "code": code_text[:4500]})
        placeholder = soup.new_tag("p")
        placeholder.string = f"NSCODEPLACEHOLDER{bid}END"
        pre.replace_with(placeholder)

    cleaned_html = str(soup)
    extracted = trafilatura.extract(
        cleaned_html,
        output_format="markdown",
        include_formatting=True,
        include_tables=True,
        include_links=False,
        include_comments=False,
        favor_recall=True,
    )

    if not extracted or count_effective_words(extracted) < 160:
        # BeautifulSoup structural fallback
        container = soup.find("article") or soup.find("main") or soup.body or soup
        for nav in container.find_all(["nav", "footer", "aside", "header"]):
            # Keep header if it's small and inside article; otherwise strip nav/footer/aside
            if nav.name != "header":
                nav.decompose()
        parts: list[str] = []
        for el in container.find_all(["h1", "h2", "h3", "h4", "p", "li", "blockquote"]):
            txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()
            if not txt:
                continue
            if el.name == "h1":
                parts.append(f"# {txt}")
            elif el.name == "h2":
                parts.append(f"## {txt}")
            elif el.name in ("h3", "h4"):
                parts.append(f"### {txt}")
            elif el.name == "blockquote":
                parts.append(f"> {txt}")
            elif el.name == "li":
                parts.append(f"- {txt}")
            else:
                parts.append(txt)
        fallback_md = "\n\n".join(parts)
        if count_effective_words(fallback_md) > count_effective_words(extracted or ""):
            extracted = fallback_md

    if not extracted:
        return "", []

    # Replace inline placeholder tokens with standalone @@CODE:cXX@@ lines
    md = re.sub(r"\s*NSCODEPLACEHOLDER(c\d+)END\s*", r"\n\n@@CODE:\1@@\n\n", extracted)
    md = re.sub(r"\n{3,}", "\n\n", md).strip()

    # Cap gently at 120 blocks / 8,000 words (never truncate at 40 paragraphs!)
    blocks = [b.strip() for b in md.split("\n\n") if b.strip()]
    kept_blocks: list[str] = []
    word_acc = 0
    for blk in blocks[:120]:
        w = count_effective_words(blk)
        if word_acc + w > 8000 and kept_blocks:
            break
        kept_blocks.append(blk)
        word_acc += w
    md = "\n\n".join(kept_blocks)

    # Keep only code blocks actually referenced in final markdown
    used_bids = set(re.findall(r"^@@CODE:(c\d+)@@$", md, flags=re.MULTILINE))
    used_code = [cb for cb in code_blocks if cb["bid"] in used_bids]
    return md, used_code


def extract_code_from_markdown(md: str) -> tuple[str, list[dict[str, str]]]:
    """Extract fenced code blocks from Markdown (e.g. GitHub README) into c01, c02..."""
    if not md:
        return "", []
    code_blocks: list[dict[str, str]] = []

    def _repl(m: re.Match[str]) -> str:
        lang = (m.group(1) or "").strip().lower()
        code = (m.group(2) or "").strip("\n")
        if len(code.strip()) < 15:
            return m.group(0)
        bid = f"c{len(code_blocks) + 1:02d}"
        code_blocks.append({"bid": bid, "type": "code", "lang": lang, "code": code[:4500]})
        return f"\n\n@@CODE:{bid}@@\n\n"

    replaced = re.sub(r"(?ms)^```([a-zA-Z0-9_+#.-]*)[ \t]*\n(.*?)^```[ \t]*$", _repl, md)
    replaced = re.sub(r"\n{3,}", "\n\n", replaced).strip()
    blocks = [b.strip() for b in replaced.split("\n\n") if b.strip()]
    kept_blocks: list[str] = []
    word_acc = 0
    for blk in blocks[:120]:
        w = count_effective_words(blk)
        if word_acc + w > 8000 and kept_blocks:
            break
        kept_blocks.append(blk)
        word_acc += w
    final_md = "\n\n".join(kept_blocks)
    used_bids = set(re.findall(r"^@@CODE:(c\d+)@@$", final_md, flags=re.MULTILINE))
    used_code = [cb for cb in code_blocks if cb["bid"] in used_bids]
    return final_md, used_code


def cluster_items(raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    clusters: list[dict[str, Any]] = []
    by_url: dict[str, dict[str, Any]] = {}

    def _merge_into(target: dict[str, Any], item: dict[str, Any]) -> None:
        sname = item.get("source_name") or item.get("source_id") or "Unknown"
        if sname not in target["source_names"]:
            target["source_names"].append(sname)
        stype = item.get("source_type") or ""
        if stype and stype not in target["source_types"]:
            target["source_types"].append(stype)

        # Prefer direct blog RSS or GitHub metadata for title/author/raw content
        if stype in ("rss", "github") and target.get("primary_source_type") not in ("rss", "github"):
            target["title"] = item["title"]
            target["author"] = item.get("author") or target["author"]
            target["suggested_category"] = item.get("suggested_category") or target["suggested_category"]
            target["primary_source_type"] = stype

        if len(item.get("raw_html") or "") > len(target.get("raw_html") or ""):
            target["raw_html"] = item["raw_html"]
        if len(item.get("raw_markdown") or "") > len(target.get("raw_markdown") or ""):
            target["raw_markdown"] = item["raw_markdown"]

        target["hn_points"] = max(target["hn_points"], int(item.get("hn_points") or 0))
        target["hn_comments"] = max(target["hn_comments"], int(item.get("hn_comments") or 0))
        target["lobsters_score"] = max(target["lobsters_score"], int(item.get("lobsters_score") or 0))
        target["github_stars"] = max(target["github_stars"], int(item.get("github_stars") or 0))
        target["is_self_post"] = target["is_self_post"] or bool(item.get("is_self_post"))
        target["is_github_repo"] = target["is_github_repo"] or bool(item.get("is_github_repo"))

        durl = (item.get("discussion_url") or "").strip()
        if durl and durl not in target["discussion_urls"]:
            target["discussion_urls"].append(durl)

        existing_voice_keys = {f"{v['platform']}:{v['author']}:{v['text'][:40]}" for v in target["community_voices"]}
        for v in item.get("community_voices") or []:
            k = f"{v['platform']}:{v['author']}:{v['text'][:40]}"
            if k not in existing_voice_keys:
                target["community_voices"].append(v)
                existing_voice_keys.add(k)

    for item in raw_items:
        curl = canonicalize_url(item.get("url") or "")
        if not curl:
            continue
        if curl in by_url:
            _merge_into(by_url[curl], item)
            continue

        # Check title-similarity clustering against existing clusters
        matched_cluster: dict[str, Any] | None = None
        for cl in clusters:
            dice, jacc, inter = title_similarity(cl["title"], item.get("title") or "")
            if (dice >= 0.78 and jacc >= 0.55 and inter >= 3) or (dice >= 0.90 and inter >= 2):
                matched_cluster = cl
                break

        if matched_cluster is not None:
            _merge_into(matched_cluster, item)
            by_url[curl] = matched_cluster
            continue

        cl = {
            "cid": make_cid(curl),
            "canonical_url": curl,
            "url": item.get("url") or curl,
            "title": (item.get("title") or "").strip(),
            "author": (item.get("author") or "Unknown").strip(),
            "published_at": item.get("published_at") or "",
            "published_ts": float(item.get("published_ts") or 0),
            "suggested_category": item.get("suggested_category") or "engineering",
            "primary_source_type": item.get("source_type") or "rss",
            "source_names": [item.get("source_name") or "Unknown"],
            "source_types": [item.get("source_type") or "rss"],
            "raw_html": item.get("raw_html") or "",
            "raw_markdown": item.get("raw_markdown") or "",
            "hn_points": int(item.get("hn_points") or 0),
            "hn_comments": int(item.get("hn_comments") or 0),
            "lobsters_score": int(item.get("lobsters_score") or 0),
            "github_stars": int(item.get("github_stars") or 0),
            "community_voices": list(item.get("community_voices") or []),
            "discussion_urls": [item["discussion_url"]] if item.get("discussion_url") else [],
            "is_self_post": bool(item.get("is_self_post")),
            "is_github_repo": bool(item.get("is_github_repo")) or "github.com/" in curl,
        }
        clusters.append(cl)
        by_url[curl] = cl

    return clusters


async def backfill_cluster(
    cl: dict[str, Any],
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    timeout: float,
    stats: Counter[str],
) -> dict[str, Any] | None:
    # Step 1: Try existing RSS HTML or Markdown first
    body_md = ""
    code_blocks: list[dict[str, str]] = []

    if cl.get("raw_html"):
        body_md, code_blocks = extract_from_html_with_code_protection(cl["raw_html"])
    if cl.get("raw_markdown") and count_effective_words(cl["raw_markdown"]) > count_effective_words(body_md):
        body_md, code_blocks = extract_code_from_markdown(cl["raw_markdown"])

    words = count_effective_words(body_md)
    needs_backfill = (
        not cl.get("is_self_post")
        and not cl.get("is_github_repo")
        and (words < 350 or ("rss" not in cl["source_types"] and "github" not in cl["source_types"]))
    )

    # Skip obvious non-article media / binary links
    low_url = cl["canonical_url"].lower()
    is_non_article_media = any(
        d in low_url
        for d in (
            "youtube.com/watch",
            "youtu.be/",
            "vimeo.com/",
            "twitter.com/",
            "x.com/",
            ".pdf",
            "arxiv.org/pdf/",
            "podcasts.apple.com",
            "open.spotify.com",
        )
    )

    if needs_backfill and not is_non_article_media:
        stats["backfill_attempted"] += 1
        async with sem:
            try:
                resp = await client.get(cl["url"], timeout=timeout, follow_redirects=True)
                ctype = (resp.headers.get("content-type") or "").lower()
                if resp.status_code == 200 and ("text/html" in ctype or "application/xhtml" in ctype or not ctype):
                    fetched_md, fetched_code = extract_from_html_with_code_protection(resp.text)
                    fetched_words = count_effective_words(fetched_md)
                    if fetched_words > words:
                        body_md = fetched_md
                        code_blocks = fetched_code
                        words = fetched_words
                        stats["backfill_succeeded"] += 1
                    else:
                        stats["backfill_no_gain"] += 1
                else:
                    stats["backfill_failed"] += 1
            except Exception:
                stats["backfill_failed"] += 1

    # Step 2: Check quality & drop stubs/paywalls/empty pages
    voices = cl.get("community_voices") or []
    total_comment_chars = sum(len(v.get("text") or "") for v in voices)
    is_rich_discussion = cl.get("is_self_post") and len(voices) >= 4 and total_comment_chars >= 1800
    is_rich_github = cl.get("is_github_repo") and words >= 220

    # Detect paywall/bot-wall stub
    head_sample = body_md[:1200]
    if not is_rich_discussion and not is_rich_github:
        if words < 280:
            stats["dropped_stub_short"] += 1
            return None
        if PAYWALL_PATTERNS.search(head_sample) and words < 480:
            stats["dropped_paywall"] += 1
            return None

    # Sort community voices by richness
    voices.sort(key=lambda v: (int(v.get("score") or 0), len(v.get("text") or "")), reverse=True)
    voices = voices[:10]

    # Build clean excerpt (no code placeholders)
    clean_excerpt_src = re.sub(r"^@@CODE:c\d+@@\s*$", "", body_md, flags=re.MULTILINE)
    clean_excerpt_src = re.sub(r"[#>*_`]+", "", clean_excerpt_src)
    clean_excerpt_src = re.sub(r"\s+", " ", clean_excerpt_src).strip()
    if not clean_excerpt_src and voices:
        clean_excerpt_src = voices[0]["text"]
    excerpt = clean_excerpt_src[:420]

    return {
        "cid": cl["cid"],
        "title": cl["title"],
        "url": cl["url"],
        "canonical_url": cl["canonical_url"],
        "author": cl["author"],
        "published_at": cl["published_at"],
        "published_ts": cl["published_ts"],
        "source_names": cl["source_names"],
        "source_types": cl["source_types"],
        "suggested_category": cl["suggested_category"],
        "hn_points": cl["hn_points"],
        "hn_comments": cl["hn_comments"],
        "lobsters_score": cl["lobsters_score"],
        "github_stars": cl["github_stars"],
        "is_self_post": cl["is_self_post"],
        "is_github_repo": cl["is_github_repo"],
        "en_word_count": words,
        "code_blocks": code_blocks,
        "body_markdown": body_md,
        "community_voices": voices,
        "discussion_urls": cl["discussion_urls"],
        "excerpt": excerpt,
    }


async def main_async(args: argparse.Namespace) -> int:
    in_path = Path(args.input)
    if not in_path.is_absolute():
        in_path = ROOT_DIR / in_path
    state_path = Path(args.state)
    if not state_path.is_absolute():
        state_path = ROOT_DIR / state_path
    workspace = Path(args.workspace)
    if not workspace.is_absolute():
        workspace = ROOT_DIR / workspace

    raw_data = json.loads(in_path.read_text(encoding="utf-8"))
    raw_items = raw_data.get("items") or []

    seen_index: dict[str, Any] = {}
    if state_path.exists():
        try:
            seen_index = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            seen_index = {}

    # Also load all canonical URLs and IDs from published docs/issues/*.json as an absolute dedup wall
    published_cids: set[str] = set()
    published_urls: set[str] = set()
    issues_dir = ROOT_DIR / "docs" / "issues"
    if issues_dir.exists():
        for ip in sorted(issues_dir.glob("20*.json")):
            try:
                idata = json.loads(ip.read_text(encoding="utf-8"))
                for art in idata.get("articles") or []:
                    if art.get("id"):
                        published_cids.add(str(art["id"]))
                    cu = canonicalize_url(art.get("url") or "")
                    if cu:
                        published_urls.add(cu)
            except Exception:
                pass

    clusters = cluster_items(raw_items)
    stats: Counter[str] = Counter()
    stats["raw_items"] = len(raw_items)
    stats["clusters_total"] = len(clusters)

    eligible: list[dict[str, Any]] = []
    for cl in clusters:
        if cl["cid"] in published_cids or cl["canonical_url"] in published_urls:
            stats["skipped_published"] += 1
            continue
        rec = seen_index.get(cl["cid"])
        if rec:
            status = rec.get("status")
            if status == "published":
                stats["skipped_published"] += 1
                continue
            if status == "rejected" and not args.include_rejected:
                prev_pts = int(rec.get("max_points") or 0)
                cur_pts = max(cl["hn_points"], cl["lobsters_score"], cl["github_stars"])
                if not (cur_pts >= 120 and cur_pts > prev_pts):
                    stats["skipped_rejected"] += 1
                    continue
                stats["revived_rejected"] += 1
        eligible.append(cl)

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 NightSignal/2.0",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    sem = asyncio.Semaphore(8)
    async with httpx.AsyncClient(headers=headers, http2=False, follow_redirects=True) as client:
        results = await asyncio.gather(
            *(backfill_cluster(cl, client, sem, args.timeout, stats) for cl in eligible)
        )

    survivors = [r for r in results if r is not None]
    # Sort survivors by composite signal score
    survivors.sort(
        key=lambda r: (
            len(r["source_names"]) * 80
            + r["hn_points"] * 1.4
            + r["hn_comments"] * 1.1
            + r["lobsters_score"] * 3.0
            + min(r["github_stars"], 1500) * 0.25
            + min(r["en_word_count"], 3500) * 0.04
        ),
        reverse=True,
    )

    raw_dir = workspace / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    # Clean stale raw files from prior workspace runs
    for old_file in raw_dir.glob("*.json"):
        try:
            old_file.unlink()
        except Exception:
            pass

    manifest_lines: list[str] = []
    cat_counts: Counter[str] = Counter()
    for item in survivors:
        atomic_write_json(raw_dir / f"{item['cid']}.json", item)
        cat_counts[item["suggested_category"]] += 1
        manifest_entry = {
            "cid": item["cid"],
            "title": item["title"],
            "url": item["url"],
            "author": item["author"],
            "sources": item["source_names"],
            "suggested_category": item["suggested_category"],
            "en_word_count": item["en_word_count"],
            "code_block_count": len(item["code_blocks"]),
            "hn_points": item["hn_points"],
            "hn_comments": item["hn_comments"],
            "lobsters_score": item["lobsters_score"],
            "github_stars": item["github_stars"],
            "community_count": len(item["community_voices"]),
            "is_self_post": item["is_self_post"],
            "is_github_repo": item["is_github_repo"],
            "published_at": item["published_at"][:10],
            "excerpt": item["excerpt"],
        }
        manifest_lines.append(json.dumps(manifest_entry, ensure_ascii=False))

    manifest_path = workspace / "manifest.jsonl"
    atomic_write_text(manifest_path, "\n".join(manifest_lines) + ("\n" if manifest_lines else ""))

    print("\n=== NightSignal Clean & Cluster Health Report ===")
    print(f"Raw items ingested    : {stats['raw_items']}")
    print(f"Cross-source clusters : {stats['clusters_total']}")
    print(f"Skipped (published)   : {stats['skipped_published']}")
    print(f"Skipped (rejected)    : {stats['skipped_rejected']} (revived: {stats['revived_rejected']})")
    print(
        f"Backfill full-text    : attempted={stats['backfill_attempted']}, "
        f"succeeded={stats['backfill_succeeded']}, no_gain={stats['backfill_no_gain']}, failed={stats['backfill_failed']}"
    )
    print(
        f"Dropped incomplete    : short_stub={stats['dropped_stub_short']}, paywall_wall={stats['dropped_paywall']}"
    )
    print(f"High-quality manifest : {len(survivors)} candidates -> {manifest_path}")
    print(f"Category breakdown    : {dict(cat_counts)}")
    return 0


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="NightSignal clean, cluster & full-text backfill")
    p.add_argument("--input", default="data/workspace/raw_sources.json")
    p.add_argument("--state", default="data/state/seen_index.json")
    p.add_argument("--workspace", default="data/workspace")
    p.add_argument("--timeout", type=float, default=15.0)
    p.add_argument("--include-rejected", action="store_true", help="Re-evaluate previously rejected (unpublished) candidates")
    return p.parse_args()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main_async(parse_args())))
