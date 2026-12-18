#!/usr/bin/env python3
"""Fetch categorized Chinese news from RSS and notify every 20 minutes.

The script fetches every 10 minutes (default) and emits one Mako notification
for new items every 20 minutes (default). It can also be called with --once
to populate the Eww JSON cache without sending a notification.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

HOME = Path.home()
CONFIG_PATH = HOME / ".config/eww/news-feeds.json"
CACHE_PATH = HOME / ".cache/eww-news.json"
STATE_PATH = HOME / ".cache/eww-news-state.json"
LOG_PATH = HOME / ".cache/eww-news.log"
SECRETS_PATH = HOME / ".config/eww/secrets.conf"

DEFAULT_CONFIG = {
    "fetch_interval": 600,
    "notify_interval": 600,
    "max_items": 80,
    "notify_items": 10,
    "blocked_source_patterns": ["大学", "学院", "学校", "研究中心"],
    "blocked_title_patterns": ["思想政治工作", "党建工作", "理论学习", "中心组学习", "开学典礼", "毕业典礼", "招生", "招聘", "讲座", "院士", "论坛", "研讨会"],
    "categories": {
        "politics": {
            "label": "时政",
            "query": "时政 OR 政治 OR 外交 OR 政策 when:1d",
            "feeds": [],
        },
        "economy": {
            "label": "经济",
            "query": "经济 OR 金融 OR 股市 OR 央行 OR 贸易 when:1d",
            "feeds": [],
        },
        "society": {
            "label": "社会",
            "query": "社会 OR 民生 OR 教育 OR 医疗 OR 交通 when:1d",
            "feeds": [],
        },
        "disaster": {
            "label": "自然灾害",
            "query": "地震 OR 洪水 OR 台风 OR 山火 OR 暴雨 OR 灾害 when:1d",
            "feeds": [],
        },
        "crime": {
            "label": "刑事",
            "query": "刑事案件 OR 警方通报 OR 法院 OR 检察院 when:1d",
            "feeds": [],
        },
    },
}


def log(message: str) -> None:
    line = f"{datetime.now().astimezone():%Y-%m-%d %H:%M:%S} {message}\n"
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass


def load_proxy() -> dict[str, str]:
    """Load proxy variables from secrets.conf without sourcing shell code."""
    proxy_keys = ("https_proxy", "http_proxy", "HTTPS_PROXY", "HTTP_PROXY")
    for key in proxy_keys:
        if os.environ.get(key):
            break
    else:
        try:
            for raw in SECRETS_PATH.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if line.startswith("export "):
                    line = line[7:].strip()
                if "=" not in line or line.startswith("#"):
                    continue
                try:
                    parts = shlex.split(line, comments=True)
                except ValueError:
                    continue
                for part in parts:
                    if "=" not in part:
                        continue
                    key, value = part.split("=", 1)
                    value = value.strip().strip('"').strip("'")
                    if key in proxy_keys and value:
                        os.environ.setdefault(key, value)
        except OSError:
            pass

    proxies: dict[str, str] = {}
    for key in ("https_proxy", "http_proxy", "HTTPS_PROXY", "HTTP_PROXY"):
        value = os.environ.get(key)
        if value:
            scheme = "https" if "https" in key.lower() else "http"
            proxies.setdefault(scheme, value)
    return proxies


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log(f"invalid config, using defaults: {exc}")
        return json.loads(json.dumps(DEFAULT_CONFIG))
    if not isinstance(config.get("categories"), dict) or not config["categories"]:
        config["categories"] = DEFAULT_CONFIG["categories"]
    for key in ("fetch_interval", "notify_interval", "max_items", "notify_items", "blocked_source_patterns", "blocked_title_patterns"):
        config.setdefault(key, DEFAULT_CONFIG[key])
    return config


def strip_html(value: str) -> str:
    value = html.unescape(value or "")
    value = re.sub(r"<script\b.*?</script>", " ", value, flags=re.I | re.S)
    value = re.sub(r"<style\b.*?</style>", " ", value, flags=re.I | re.S)
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def parse_datetime(value: str) -> datetime:
    value = (value or "").strip()
    if not value:
        return datetime.now(timezone.utc)
    try:
        if "T" in value and ("Z" in value or "+" in value or "-" in value[10:]):
            return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
        return parsedate_to_datetime(value).astimezone(timezone.utc)
    except Exception:
        return datetime.now(timezone.utc)


def google_news_url(query: str) -> str:
    q = urllib.parse.quote_plus(query.strip())
    return (
        "https://news.google.com/rss/search?"
        f"q={q}&hl=zh-CN&gl=CN&ceid=CN:zh-Hans"
    )


def feed_urls(category: str, spec: dict) -> list[str]:
    urls = [str(item).strip() for item in spec.get("feeds", []) if str(item).strip()]
    query = str(spec.get("query", "")).strip()
    if query:
        urls.insert(0, google_news_url(query))
    return urls


def parse_feed(data: bytes, source_name: str, category: str, label: str) -> list[dict]:
    root = ET.fromstring(data)
    items: list[dict] = []

    rss_items = root.findall(".//item")
    if rss_items:
        for entry in rss_items:
            title = strip_html(entry.findtext("title") or "")
            link = (entry.findtext("link") or "").strip()
            if not title:
                continue
            desc = (
                entry.findtext("description")
                or entry.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
                or ""
            )
            published = parse_datetime(entry.findtext("pubDate") or entry.findtext("date") or "")
            source = strip_html(entry.findtext("source") or "") or source_name
            item_id = hashlib.sha1((link or title).encode("utf-8", "ignore")).hexdigest()[:16]
            items.append(
                {
                    "id": item_id,
                    "title": title,
                    "url": link,
                    "summary": strip_html(desc)[:900],
                    "source": source,
                    "category": category,
                    "category_label": label,
                    "published": published.isoformat(),
                    "published_display": published.astimezone().strftime("%m-%d %H:%M"),
                }
            )
        return items

    atom_ns = "{http://www.w3.org/2005/Atom}"
    for entry in root.findall(f".//{atom_ns}entry"):
        title = strip_html(entry.findtext(f"{atom_ns}title") or "")
        if not title:
            continue
        link = ""
        for link_el in entry.findall(f"{atom_ns}link"):
            href = link_el.attrib.get("href", "")
            rel = link_el.attrib.get("rel", "alternate")
            if href and rel in ("alternate", ""):
                link = href
                break
        if not link:
            link = (entry.findtext(f"{atom_ns}link") or "").strip()
        desc = (
            entry.findtext(f"{atom_ns}content")
            or entry.findtext(f"{atom_ns}summary")
            or ""
        )
        published = parse_datetime(
            entry.findtext(f"{atom_ns}published") or entry.findtext(f"{atom_ns}updated") or ""
        )
        source = strip_html(entry.findtext(f"{atom_ns}source/{atom_ns}title") or "") or source_name
        item_id = hashlib.sha1((link or title).encode("utf-8", "ignore")).hexdigest()[:16]
        items.append(
            {
                "id": item_id,
                "title": title,
                "url": link,
                "summary": strip_html(desc)[:900],
                "source": source,
                "category": category,
                "category_label": label,
                "published": published.isoformat(),
                "published_display": published.astimezone().strftime("%m-%d %H:%M"),
            }
        )
    return items


def fetch_feed(url: str, source_name: str, category: str, label: str, proxies: dict[str, str]) -> list[dict]:
    if url.startswith("file://"):
        path = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path))
        data = path.read_bytes()
    elif not re.match(r"^https?://", url):
        data = Path(url).expanduser().read_bytes()
    else:
        response = requests.get(
            url,
            headers={"User-Agent": "EwwNews/1.0"},
            proxies=proxies or None,
            timeout=20,
        )
        response.raise_for_status()
        data = response.content
    return parse_feed(data, source_name, category, label)


def fetch_all(config: dict) -> list[dict]:
    proxies = load_proxy()
    all_items: list[dict] = []
    seen_ids: set[str] = set()
    seen_titles: set[str] = set()
    blocked_sources = [str(value) for value in config.get("blocked_source_patterns", [])]
    blocked_titles = [str(value) for value in config.get("blocked_title_patterns", [])]
    categories = config.get("categories", {})

    def blocked(item: dict) -> bool:
        text = f"{item.get('source', '')} {item.get('title', '')}"
        return any(token and token in text for token in blocked_sources + blocked_titles)

    def title_key(item: dict) -> str:
        title = re.sub(r"\s+", "", item.get("title", ""))
        title = title.split(" - ")[0]
        return title.lower()
    for category, spec in categories.items():
        label = str(spec.get("label") or category)
        for url in feed_urls(category, spec):
            try:
                feed_items = fetch_feed(url, label, category, label, proxies)
                for item in feed_items:
                    if item["id"] in seen_ids or title_key(item) in seen_titles:
                        continue
                    if blocked(item):
                        continue
                    seen_ids.add(item["id"])
                    seen_titles.add(title_key(item))
                    all_items.append(item)
                log(f"fetched {len(feed_items)} from {url[:90]}")
            except Exception as exc:
                log(f"feed failed: {url[:90]}: {exc}")
    return all_items


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def save_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def notify(items: list[dict], limit: int = 10) -> None:
    if not items:
        return
    ordered = sorted(items, key=lambda item: item.get("published", ""), reverse=True)[: max(1, int(limit or 10))]
    counts: dict[str, int] = {}
    for item in ordered:
        label = item.get("category_label") or item.get("category") or "资讯"
        counts[label] = counts.get(label, 0) + 1
    summary = " · ".join(f"{label} {count}" for label, count in counts.items())
    top = "\n".join(
        f"• {item['title']} — {item['source']}" for item in ordered
    )
    body = f"{summary}\n{top}".strip()
    title = f"新闻更新 · {len(ordered)} 条"
    try:
        subprocess.run(
            [
                "notify-send",
                "--app-name=News",
                "--urgency=normal",
                "--icon=news",
                "--expire-time=15000",
                title,
                body,
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
        log(f"notification sent: {len(ordered)} items")
    except Exception as exc:
        log(f"notify failed: {exc}")


def fetch_cycle(config: dict, notify_now: bool = True) -> None:
    now = datetime.now(timezone.utc)
    items = fetch_all(config)
    previous_cache = load_json(CACHE_PATH, {})
    previous_items = previous_cache.get("items", []) if isinstance(previous_cache, dict) else []
    if not items and previous_items:
        log("no feed items fetched; keeping existing cache")
        items = previous_items

    unique: dict[str, dict] = {}
    for item in items + previous_items:
        if item.get("id") and item["id"] not in unique:
            unique[item["id"]] = item
    cutoff = now - timedelta(days=7)
    merged = []
    for item in unique.values():
        try:
            if parse_datetime(item.get("published", "")) < cutoff:
                continue
        except Exception:
            pass
        merged.append(item)
    merged.sort(key=lambda item: item.get("published", ""), reverse=True)
    merged = merged[: int(config.get("max_items", 150))]

    state = load_json(STATE_PATH, {})
    if not isinstance(state, dict):
        state = {}
    seen = state.get("seen", {})
    if not isinstance(seen, dict):
        seen = {}
    pending = state.get("pending", [])
    if not isinstance(pending, list):
        pending = []

    # Discover items not yet seen. The first run seeds the seen table and
    # queues all available articles for the first digest.
    fresh: list[dict] = []
    for item in merged:
        if item["id"] not in seen:
            seen[item["id"]] = now.timestamp()
            fresh.append(item)
            pending.append(item)

    # Prune seen entries older than 30 days.
    cutoff_ts = now.timestamp() - 30 * 86400
    seen = {key: value for key, value in seen.items() if float(value or 0) >= cutoff_ts}

    labels = {key: str(spec.get("label") or key) for key, spec in config.get("categories", {}).items()}
    counts = {key: 0 for key in labels}
    for item in merged:
        category = item.get("category")
        if category in counts:
            counts[category] += 1

    cache = {
        "updated": now.timestamp(),
        "updated_display": now.astimezone().strftime("%Y-%m-%d %H:%M"),
        "items": merged,
        "category_counts": counts,
        "labels": labels,
    }
    save_json(CACHE_PATH, cache)

    last_notify = float(state.get("last_notify", 0) or 0)
    interval = float(config.get("notify_interval", 1200) or 1200)
    if notify_now and pending and (last_notify <= 0 or now.timestamp() - last_notify >= interval):
        notify(pending, int(config.get("notify_items", 10) or 10))
        pending = []
        last_notify = now.timestamp()

    save_json(
        STATE_PATH,
        {
            "seen": seen,
            "pending": pending,
            "last_notify": last_notify,
        },
    )
    log(f"cache updated: {len(merged)} items, {len(fresh)} new, pending {len(pending)}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch news RSS and notify via Mako/Eww.")
    parser.add_argument("--once", action="store_true", help="fetch once and populate the Eww cache without looping")
    args = parser.parse_args()
    config = load_config()
    if args.once:
        fetch_cycle(config)
        return 0

    log("news fetcher started")
    fetch_interval = float(config.get("fetch_interval", 600) or 600)
    while True:
        try:
            fetch_cycle(config)
        except Exception as exc:
            log(f"cycle failed: {exc}")
        time.sleep(max(60.0, fetch_interval))


if __name__ == "__main__":
    sys.exit(main())
