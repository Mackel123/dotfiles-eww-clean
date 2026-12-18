#!/usr/bin/env python3
"""Resolve a news item, fetch its article text, and produce preview data."""

from __future__ import annotations

import html
import json
import os
import re
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import importlib.util

spec = importlib.util.spec_from_file_location("news_fetch", HERE / "news-fetch.py")
nf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nf)

CACHE_PATH = nf.CACHE_PATH
SELECTED_PATH = Path.home() / ".cache/eww-news-selected.json"


def clean_article(soup: BeautifulSoup, title: str, source: str) -> str:
    for tag in soup(["script", "style", "noscript", "svg", "canvas", "iframe", "form", "button", "nav", "header", "footer", "aside"]):
        tag.decompose()

    candidates = []
    for selector in (
        "article",
        "main",
        "[role=main]",
        "[itemprop=articleBody]",
        ".article-content",
        ".article_content",
        ".post-content",
        ".entry-content",
        ".content",
    ):
        candidates.extend(soup.select(selector))
    if not candidates:
        candidates = [soup.body] if soup.body else [soup]

    best = ""
    for node in candidates:
        parts = []
        for p in node.find_all("p"):
            text = re.sub(r"\s+", " ", p.get_text(" ", strip=True))
            if len(text) < 20:
                continue
            parts.append(text)
        text = "\n\n".join(parts)
        if len(text) > len(best):
            best = text
    if len(best) < 200:
        # Some sites use div-based paragraphs.
        for node in candidates:
            text = re.sub(r"\s+", " ", node.get_text(" ", strip=True))
            if len(text) > len(best):
                best = text
    if len(best) < 80:
        return ""
    # Remove duplicated title/source lines and common footer boilerplate.
    lines = [line.strip() for line in best.split("\n\n") if line.strip()]
    cleaned = []
    boilerplate = re.compile(r"(沪公网|互联网新闻信息服务许可证|增值电信业务经营许可证|Copyright|©|责任编辑|免责声明|扫描二维码|关注我们|分享到|原标题[:：])", re.I)
    for line in lines:
        low = re.sub(r"\s+", "", line).lower()
        if cleaned and low == re.sub(r"\s+", "", cleaned[-1]).lower():
            continue
        if not cleaned and low in {re.sub(r"\s+", "", title).lower()}:
            continue
        if boilerplate.search(line):
            continue
        cleaned.append(line)
    return "\n\n".join(cleaned)


def measure(text: str, px: int, width: int = 464, bold: bool = False) -> int:
    try:
        import gi
        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        from gi.repository import Pango, PangoCairo
        import cairo

        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)
        context = cairo.Context(surface)
        layout = PangoCairo.create_layout(context)
        font = Pango.FontDescription("Maple Mono NF")
        font.set_absolute_size(px * Pango.SCALE)
        if bold:
            font.set_weight(Pango.Weight.BOLD)
        layout.set_font_description(font)
        layout.set_width(width * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_text(text or " ", -1)
        return layout.get_pixel_size()[1]
    except Exception:
        # Conservative fallback: about 0.8 CJK characters per px at 12px.
        lines = max(1, int(len(text) / 46) + 1)
        return int(lines * px * 1.45)


def build(item: dict) -> dict:
    proxies = nf.load_proxy()
    url = item.get("url") or ""
    full_url = url
    if "news.google.com" in url:
        try:
            from googlenewsdecoder import gnewsdecoder

            result = gnewsdecoder(url, proxy=proxies.get("https") or proxies.get("http"), timeout=20)
            if result.get("success") and result.get("decoded_url"):
                full_url = result["decoded_url"]
        except Exception as exc:
            nf.log(f"google decode failed: {exc}")

    content = ""
    if full_url:
        try:
            response = requests.get(
                full_url,
                headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"},
                proxies=proxies or None,
                timeout=25,
            )
            response.raise_for_status()
            response.encoding = response.apparent_encoding or response.encoding
            soup = BeautifulSoup(response.text, "lxml")
            content = clean_article(soup, item.get("title", ""), item.get("source", ""))
        except Exception as exc:
            nf.log(f"article fetch failed: {full_url[:120]}: {exc}")

    fallback = item.get("summary") or ""
    if not content:
        content = fallback
    height = (
        10
        + 28
        + 18
        + measure(item.get("title") or "", 18, 464, True)
        + 8
        + measure(content, 12, 464)
        + 8
        + 18
        + 46
        + 10
    )
    height = max(170, min(680, height + 10))
    result = dict(item)
    result.update(
        {
            "content": content,
            "content_is_fallback": not bool(content and content != fallback),
            "full_url": full_url,
            "height": int(height),
        }
    )
    return result


def main() -> int:
    if len(sys.argv) < 2:
        return 2
    item_id = sys.argv[1]
    cache = nf.load_json(CACHE_PATH, {})
    items = cache.get("items", []) if isinstance(cache, dict) else []
    item = next((entry for entry in items if entry.get("id") == item_id), None)
    if not item:
        return 1
    result = build(item)
    nf.save_json(SELECTED_PATH, result)
    print(result["height"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
