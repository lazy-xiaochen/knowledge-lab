"""One explicit search per question. Returned URLs are never fetched by the backend."""

import re
from datetime import UTC, datetime
from itertools import zip_longest
from urllib.parse import urlsplit

from app.rag import provider, web
from app.services.accounts import digest


def clean(value, limit):
    if not isinstance(value, str):
        return ""
    return " ".join(value.replace("\0", "").split())[:limit]


def sources(data):
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise provider.unavailable("搜索服务未返回有效的结果列表")
    items = []
    seen = set()
    fetched_at = datetime.now(UTC).isoformat()
    for row in data["results"][:5]:
        if not isinstance(row, dict) or not isinstance(row.get("url"), str):
            continue
        try:
            url = web.canonical(row["url"])
            host = urlsplit(url).hostname
        except (ValueError, UnicodeError):
            continue
        # Only allow DNS names with a textual suffix, never literal IPs or local paths.
        if not host or not re.search(r"\.(?:[a-z]{2,63}|xn--[a-z0-9-]+)$", host):
            continue
        text = clean(row.get("summary"), 1200) or clean(row.get("snippet"), 1200)
        if len(text) < 4 or url in seen or text in seen:
            continue
        seen.update((url, text))
        date = clean(row.get("date"), 10)
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            text = f"发布日期 {date}。{text}"
        items.append(
            dict(
                kind="web",
                chunk="web-" + digest(url),
                title=clean(row.get("title"), 180) or host,
                section=host,
                text=text,
                url=url,
                fetched_at=fetched_at,
            )
        )
    if data["results"] and not items:
        raise provider.unavailable("搜索结果没有可安全展示的链接和摘要，请更换搜索词")
    return items


def search(cfg, query):
    data = list(provider.call(cfg, "search", {"query": query}, timeout=cfg.kl_web_timeout))
    return sources(data[0])


def combine(cfg, local, pages):
    if not pages:
        return local
    # Alternate both ranked lists so a large document can't crowd out every web result.
    candidates = [item for pair in zip_longest(pages, local) for item in pair if item]
    budget = cfg.kl_context_chars
    result = []
    for item in candidates:
        if len(result) >= cfg.kl_top_k:
            break
        budget -= len(item.get("filename") or item["title"]) + len(item["section"]) + 32
        if budget < 80:
            break
        limit = budget // 2 if not result and local and len(candidates) > 1 else budget
        text = item["text"][:limit]
        result.append({**item, "text": text})
        budget -= len(text)
    return result
