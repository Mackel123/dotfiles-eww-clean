#!/usr/bin/env python3
"""Notify on new Thunderbird mail using the account INBOX mbox files.

The watcher is independent of Thunderbird's UI and can therefore run alongside
the headless Thunderbird service. It parses the complete message, extracts
verification codes, and sends Mako notifications with Pango markup.
"""

from __future__ import annotations

import email
import email.policy
import hashlib
import html
import json
import mailbox
import re
import subprocess
import sys
import time
from pathlib import Path

from bs4 import BeautifulSoup

HOME = Path.home()
PROFILE_ROOT = HOME / ".thunderbird"
STATE_PATH = HOME / ".cache" / "thunderbird-mail-watcher.json"
POLL_SECONDS = 1.0

# Keywords that usually precede or follow a verification code.
KEYWORDS = (
    r"(?:验证码|驗證碼|动态码|動態碼|安全码|安全碼|校验码|校驗碼|确认码|確認碼|"
    r"动态密码|動態密碼|一次性密码|一次性密碼|verification\s*code|verification\s*number|"
    r"verification\s*password|one[- ]time\s*(?:code|password)|otp|login\s*code|"
    r"sign[- ]in\s*code|auth(?:entication)?\s*code|security\s*code|passcode|code)"
)
CODE = r"[A-Za-z0-9-]{4,8}"
OTP_PATTERNS = (
    re.compile(rf"(?:{KEYWORDS})[^0-9A-Za-z]{{0,40}}({CODE})", re.I | re.S),
    re.compile(rf"({CODE})[^0-9A-Za-z]{{0,80}}(?:{KEYWORDS})", re.I | re.S),
)


def log(message: str) -> None:
    print(time.strftime("%F %T"), message, flush=True)


def find_profile() -> Path | None:
    candidates = []
    for path in sorted(PROFILE_ROOT.glob("*.default*")):
        if (path / "prefs.js").is_file() and (path / "ImapMail").is_dir():
            candidates.append(path)
    return candidates[0] if candidates else None


def inbox_files(profile: Path) -> list[Path]:
    return sorted((profile / "ImapMail").glob("*/INBOX"))


def load_state() -> dict:
    try:
        data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {"seen": {}, "signatures": {}}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE_PATH)


def decode_header_value(value: object) -> str:
    if value is None:
        return ""
    return str(value).replace("\r", " ").replace("\n", " ").strip()


def html_to_text(value: str) -> str:
    soup = BeautifulSoup(value, "lxml")
    for tag in soup(["script", "style", "noscript", "svg", "head"]):
        tag.decompose()
    text = soup.get_text("\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def body_text(message: email.message.Message) -> str:
    try:
        part = message.get_body(preferencelist=("plain", "html"))
    except Exception:
        part = None
    if part is not None:
        try:
            content = part.get_content()
        except Exception:
            content = ""
            try:
                payload = part.get_payload(decode=True) or b""
                content = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
            except Exception:
                pass
        if isinstance(content, bytes):
            content = content.decode("utf-8", errors="replace")
        if part.get_content_type() == "text/html":
            return html_to_text(str(content))
        return str(content).strip()

    chunks: list[str] = []
    for sub in message.walk():
        if sub.is_multipart() or sub.get_content_disposition() == "attachment":
            continue
        ctype = sub.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        try:
            content = sub.get_content()
        except Exception:
            continue
        if isinstance(content, bytes):
            content = content.decode("utf-8", errors="replace")
        if sub.get_content_type() == "text/html":
            content = html_to_text(str(content))
        if str(content).strip():
            chunks.append(str(content).strip())
    return "\n\n".join(chunks).strip()


def is_code(value: str) -> bool:
    if not re.fullmatch(CODE, value):
        return False
    if not any(ch.isdigit() for ch in value):
        return False
    if value.isdigit() and len(value) == 4 and 1900 <= int(value) <= 2100:
        return False
    return True


KEYWORD_RE = re.compile(KEYWORDS, re.I)
TOKEN_RE = re.compile(r"(?<![A-Za-z0-9-])([A-Za-z0-9-]{4,8})(?![A-Za-z0-9-])")


def extract_codes(subject: str, body: str) -> tuple[str, list[str]]:
    text = subject + "\n" + body
    keyword_positions = [m.start() for m in KEYWORD_RE.finditer(text)]
    if not keyword_positions:
        return "", []

    candidates: list[tuple[int, int, str]] = []
    for match in TOKEN_RE.finditer(text):
        candidate = match.group(1).strip("-")
        if not is_code(candidate):
            continue
        # The nearest OTP keyword must be within a normal sentence/line.
        distance = min(abs(match.start() - pos) for pos in keyword_positions)
        if distance <= 120:
            candidates.append((distance, match.start(), candidate))

    codes: list[str] = []
    for _, _, candidate in sorted(candidates):
        if candidate not in codes:
            codes.append(candidate)
    return (codes[0] if codes else ""), codes


def render_markup(text: str, codes: list[str]) -> str:
    escaped = html.escape(text, quote=False)
    for code in sorted(set(codes), key=len, reverse=True):
        pattern = re.compile(
            r"(?<![A-Za-z0-9-])" + re.escape(code) + r"(?![A-Za-z0-9-])",
            re.I,
        )
        escaped = pattern.sub(
            lambda m: f'<span foreground="#ffb4ab" weight="bold">{html.escape(m.group(0), quote=False)}</span>',
            escaped,
        )
    return escaped


def message_key(rel: str, message: email.message.Message, raw: bytes) -> str:
    mid = decode_header_value(message.get("Message-ID"))
    if not mid:
        mid = "sha256:" + hashlib.sha256(raw).hexdigest()
    return f"{rel}|{mid}"


def parse_message(raw: bytes) -> tuple[email.message.Message, str, str, str, str]:
    message = email.message_from_bytes(raw, policy=email.policy.default)
    subject = decode_header_value(message.get("Subject"))
    sender = decode_header_value(message.get("From"))
    date = decode_header_value(message.get("Date"))
    body = body_text(message)
    attachments = [
        part.get_filename()
        for part in message.iter_attachments()
        if part.get_filename()
    ]
    if attachments:
        body += "\n\n[附件] " + ", ".join(attachments)
    return message, subject, sender, date, body


def notify_email(subject: str, sender: str, date: str, body: str) -> None:
    otp, codes = extract_codes(subject, body)
    summary = f"验证码 {otp} · {subject}" if otp else (subject or "新邮件")
    prefix = f"验证码：{otp}\n\n" if otp else ""
    full_text = f"{prefix}{sender} · {date}\n\n{body}".strip()

    markup = render_markup(full_text, codes)
    cmd = [
        "notify-send",
        "--app-name=Thunderbird",
        "--icon=thunderbird",
        "--urgency=normal",
        "--hint=string:desktop-entry:thunderbird",
        "--hint=string:body-markup:true",
        html.escape(summary, quote=False),
        markup,
    ]
    try:
        subprocess.run(cmd, check=False, timeout=10)
    except Exception as exc:
        log(f"notify-send failed: {exc}")


def scan_inbox(profile: Path, path: Path, state: dict, initialize: bool) -> int:
    rel = str(path.relative_to(profile))
    try:
        box = mailbox.mbox(str(path), create=False)
    except Exception as exc:
        log(f"cannot open {rel}: {exc}")
        return 0

    new_count = 0
    try:
        for key in box.iterkeys():
            try:
                raw = box.get_bytes(key)
            except Exception:
                continue
            message = email.message_from_bytes(raw, policy=email.policy.default)
            seen_key = message_key(rel, message, raw)
            if seen_key in state["seen"]:
                continue
            if initialize:
                state["seen"][seen_key] = int(time.time())
                continue
            message, subject, sender, date, body = parse_message(raw)
            log(f"new mail: {subject[:100]} from {sender[:100]}")
            notify_email(subject, sender, date, body)
            state["seen"][seen_key] = int(time.time())
            new_count += 1
    finally:
        try:
            box.close()
        except Exception:
            pass
    return new_count


def main() -> int:
    profile = find_profile()
    if profile is None:
        log("no Thunderbird profile with ImapMail found")
        return 1

    state = load_state()
    boxes = inbox_files(profile)
    if not boxes:
        log("no INBOX mbox files found")
        return 0

    first_run = not state.get("seen") and not state.get("signatures")
    if first_run:
        for path in boxes:
            scan_inbox(profile, path, state, initialize=True)
        for path in boxes:
            try:
                st = path.stat()
                state["signatures"][str(path.relative_to(profile))] = f"{st.st_size}:{st.st_mtime_ns}"
            except OSError:
                pass
        save_state(state)
        log(f"initialized watcher for {len(boxes)} INBOX folders")

    while True:
        for path in boxes:
            rel = str(path.relative_to(profile))
            try:
                st = path.stat()
                signature = f"{st.st_size}:{st.st_mtime_ns}"
            except OSError:
                continue
            if state.get("signatures", {}).get(rel) == signature:
                continue
            # A newly appearing file is initialized rather than flooded.
            initialize = rel not in state.get("signatures", {})
            try:
                scan_inbox(profile, path, state, initialize=initialize)
                state.setdefault("signatures", {})[rel] = signature
                save_state(state)
            except Exception as exc:
                log(f"scan failed for {rel}: {exc}")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    sys.exit(main())
