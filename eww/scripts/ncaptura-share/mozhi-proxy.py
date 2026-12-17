#!/usr/bin/env python3
"""Small local Mozhi-compatible endpoint for ncaptura.

ncaptura's Bing backend currently returns HTTP 401 and the public Mozhi
instances are unreachable from this network.  This endpoint implements the
small part of the Mozhi API ncaptura uses, backed by MyMemory (which works
here).  Configure ncaptura with backend=mozhi and mozhi_url=http://127.0.0.1:3929.
"""
import json
import re
import sys
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = 3929


def has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u3400-\u9fff\uf900-\ufaff]", text))


def target_for(text: str, target: str) -> tuple[str, str]:
    target = (target or "auto").strip()
    source = "zh-CN" if has_cjk(text) else "en"
    if not target or target.lower() == "auto":
        target = "en" if source == "zh-CN" else "zh-CN"
    if target.lower() == source.lower():
        target = "en" if source == "zh-CN" else "zh-CN"
    return source, target


def translate(text: str, source: str, target: str) -> str:
    # MyMemory's anonymous endpoint accepts up to roughly 500 characters per
    # request; split long OCR results at paragraph boundaries.
    chunks = []
    remaining = text
    while len(remaining) > 450:
        cut = remaining.rfind("\n", 0, 450)
        if cut < 100:
            cut = remaining.rfind("。", 0, 450)
        if cut < 100:
            cut = remaining.rfind(".", 0, 450)
        if cut < 100:
            cut = 450
        chunks.append(remaining[: cut + 1])
        remaining = remaining[cut + 1 :]
    if remaining:
        chunks.append(remaining)

    out = []
    for chunk in chunks:
        query = urllib.parse.urlencode(
            {"q": chunk, "langpair": f"{source}|{target}"}
        )
        url = f"https://api.mymemory.translated.net/get?{query}"
        with urllib.request.urlopen(url, timeout=15) as resp:
            data = json.load(resp)
        translated = (data.get("responseData") or {}).get("translatedText")
        if not translated:
            raise RuntimeError(data.get("responseDetails") or "translation failed")
        out.append(translated)
    return "".join(out)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write((fmt % args) + "\n")

    def send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/translate":
            self.send_json({"error": "not found"}, 404)
            return
        q = urllib.parse.parse_qs(parsed.query)
        text = (q.get("text") or [""])[0]
        to = (q.get("to") or ["auto"])[0]
        if not text:
            self.send_json({"translated-text": "", "error": "empty text"})
            return
        try:
            source, target = target_for(text, to)
            translated = translate(text, source, target)
            self.send_json(
                {
                    "translated-text": translated,
                    "auto-detected-language": source,
                    "target-language": target,
                }
            )
        except Exception as exc:
            self.send_json({"translated-text": "", "error": str(exc)})


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
