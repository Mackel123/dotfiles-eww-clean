#!/usr/bin/env python3
"""Minimal DSH Web client used by the Eww AI dialog.

Uses the authenticated DSH Web RPC (no browser page) to create a Session with
the requested agent preset, send a prompt, and read its durable output.

Approvals are not answered by this helper yet; it only reports when a turn
does not finish (for example while waiting for approval).
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

STATE = Path(os.environ.get("EWW_DSH_STATE", str(Path.home() / ".cache/eww-dsh-chat.json")))
SELECTION = Path.home() / ".cache/eww-dsh-selection.json"
COOKIE = Path(os.environ.get("EWW_DSH_COOKIE", str(Path.home() / ".cache/eww-dsh-cookies.txt")))
DEFAULT_CWD = Path.home() / "Documents/deepseek-harness/default-workspace"
DEFAULT_BASE = "http://127.0.0.1:3080"
MODES = ("standard", "cordis", "assistant")


class DshError(RuntimeError):
    pass


def _json(url: str, opener, method: str = "GET", payload=None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["content-type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(req, timeout=90) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def _find_token_url() -> str | None:
    """Find the tokenized DSH Web URL in the current user's Vimma args."""
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            raw = (proc / "cmdline").read_bytes()
        except OSError:
            continue
        for entry in raw.split(b"\0"):
            text = entry.decode("utf-8", "replace")
            if text.startswith(("http://127.0.0.1:3080", "http://localhost:3080")) and "token=" in text:
                return text
    return None


def _base_url() -> str:
    token_url = _find_token_url()
    if token_url:
        m = re.match(r"^(https?://[^/]+)", token_url)
        if m:
            return m.group(1)
    return DEFAULT_BASE


def _auth() -> tuple[str, http.cookiejar.MozillaCookieJar]:
    """Load or create the signed browser cookie from the launch-token URL."""
    jar = http.cookiejar.MozillaCookieJar(str(COOKIE))
    if COOKIE.exists():
        try:
            jar.load(ignore_discard=True, ignore_expires=False)
        except Exception:
            jar = http.cookiejar.MozillaCookieJar(str(COOKIE))
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    token_url = _find_token_url()
    base = _base_url()
    if token_url:
        try:
            opener.open(token_url, timeout=15).read()
        except Exception:
            pass
        try:
            COOKIE.parent.mkdir(parents=True, exist_ok=True)
            jar.save(ignore_discard=True, ignore_expires=True)
            os.chmod(COOKIE, 0o600)
        except Exception:
            pass
    return base, jar


def _rpc_with(base: str, jar, method: str, args: dict):
    rid = str(uuid.uuid4())
    body = {
        "type": "client-request",
        "rpcId": rid,
        "method": method,
        "payload": {"args": args},
    }
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    status, raw = _json(f"{base}/api/{method}", opener, "POST", body)
    if status in (401, 403):
        raise PermissionError(status)
    if status != 200:
        raise DshError(f"DSH HTTP {status} on {method}")
    try:
        obj = json.loads(raw)
    except Exception as exc:
        raise DshError(f"DSH returned non-JSON on {method}: {exc}") from exc
    if obj.get("type") != "server-response" or obj.get("rpcId") != rid:
        raise DshError(f"DSH response envelope mismatch on {method}")
    result = obj.get("result") or {}
    if not result.get("ok"):
        err = result.get("error") or {}
        raise DshError(f"{err.get('code', 'error')}: {err.get('message', '')}")
    return result.get("value")


def rpc(method: str, args: dict):
    base, jar = _auth()
    try:
        return _rpc_with(base, jar, method, args)
    except PermissionError:
        # The cookie may be stale after a DSH web restart; re-authenticate once.
        base, jar = _auth()
        return _rpc_with(base, jar, method, args)


def create_session(mode: str, cwd: str) -> str:
    if mode not in MODES:
        raise DshError(f"unknown mode: {mode}")
    value = rpc("session/create", {"request": {"cwd": cwd, "agentPreset": mode}})
    sid = value.get("sessionId")
    if not sid:
        raise DshError("DSH did not return a session id")
    return sid


def _events(session_id: str, max_messages: int = 200) -> list[dict]:
    value = rpc("session/events", {
        "request": {
            "address": {"kind": "session", "sessionId": session_id},
            "maxMessages": max_messages,
        }
    })
    return value.get("records") or []


def _assistant_text(message: dict) -> tuple[str, str]:
    """Return (final text, reasoning text) from one assistant/message."""
    content = ((message or {}).get("message") or {}).get("content") or []
    text, reasoning = [], []
    for part in content:
        if not isinstance(part, dict):
            continue
        if part.get("type") == "text":
            text.append(part.get("text") or "")
        elif part.get("type") == "reasoning":
            reasoning.append(part.get("text") or "")
    return "\n".join(x for x in text if x), "\n".join(x for x in reasoning if x)


def _latest_turn(records: list[dict], since_end: int):
    """Find the newest completed turn after since_end and its last assistant text."""
    last_end = None
    for rec in records:
        event = rec.get("event") or {}
        if event.get("type") == "turn/end":
            seq = event.get("seq")
            if isinstance(seq, int) and seq > since_end:
                last_end = event
    if last_end is None:
        return None
    end_seq = last_end.get("seq")
    # Collect assistant messages in this turn (after the previous turn/end).
    prev_end = since_end
    for rec in records:
        event = rec.get("event") or {}
        if event.get("type") == "turn/end" and event.get("seq") == end_seq:
            break
        if event.get("type") == "turn/end":
            prev_end = max(prev_end, event.get("seq", -1))
    text = reasoning = ""
    for rec in records:
        event = rec.get("event") or {}
        seq = event.get("seq")
        if event.get("type") == "assistant/message" and isinstance(seq, int) and prev_end < seq <= end_seq:
            text, reasoning = _assistant_text(event.get("data") or {})
    reason = (last_end.get("data") or {}).get("reason") or {}
    return end_seq, text, reasoning, reason


def catalog() -> dict:
    return rpc("session/modelCatalog", {})


def _all_models(cat: dict):
    for group in cat.get("groups") or []:
        for model in group.get("models") or []:
            yield group, model


def _short_model(name: str) -> str:
    return (name or "").replace("DeepSeek-", "").replace("deepseek-", "") or "model"


def selection(default_if_missing: bool = True) -> dict:
    try:
        stored = json.loads(SELECTION.read_text())
    except Exception:
        stored = {}
    cat = {}
    try:
        cat = catalog()
    except Exception:
        cat = {}
    default = (cat.get("default") or {})
    sel = {
        "provider": stored.get("provider") or default.get("provider") or "deepseek-account",
        "model": stored.get("model") or default.get("model") or "deepseek-flash",
        "reasoningEffort": stored.get("reasoningEffort") or default.get("reasoningEffort") or "high",
    }
    groups = cat.get("groups") if isinstance(cat, dict) else None
    model_obj = None
    if groups:
        for group, model in _all_models(cat):
            if group.get("id") == sel["provider"] and model.get("id") == sel["model"]:
                model_obj = model
                break
    if model_obj and model_obj.get("reasoning"):
        efforts = [e.get("id") for e in model_obj["reasoning"].get("efforts", []) if e.get("id")]
        if efforts and sel["reasoningEffort"] not in efforts:
            sel["reasoningEffort"] = model_obj["reasoning"].get("defaultEffort") or efforts[0]
    if default_if_missing and not SELECTION.exists():
        save_selection(sel)
    out = dict(sel)
    out["modelShort"] = _short_model(model_obj.get("name") if model_obj else sel["model"])
    out["effortShort"] = str(sel["reasoningEffort"]).capitalize()
    return out


def save_selection(sel: dict) -> None:
    SELECTION.parent.mkdir(parents=True, exist_ok=True)
    SELECTION.write_text(json.dumps({
        "provider": sel["provider"],
        "model": sel["model"],
        "reasoningEffort": sel.get("reasoningEffort"),
    }, ensure_ascii=False))
    os.chmod(SELECTION, 0o600)


def apply_selection(session_id: str, sel: dict | None = None) -> dict:
    sel = sel or selection()
    request = {
        "sessionId": session_id,
        "provider": sel["provider"],
        "model": sel["model"],
    }
    if sel.get("reasoningEffort"):
        request["reasoningEffort"] = sel["reasoningEffort"]
    return rpc("session/selectModel", {"request": request})


def cycle_model() -> dict:
    sel = selection()
    cat = catalog()
    entries = list(_all_models(cat))
    if not entries:
        return sel
    current = (sel["provider"], sel["model"])
    ids = [(g.get("id"), m.get("id")) for g, m in entries]
    try:
        idx = (ids.index(current) + 1) % len(ids)
    except ValueError:
        idx = 0
    g, m = entries[idx]
    sel.update({"provider": g.get("id"), "model": m.get("id")})
    # Choose a valid effort for the new model.
    if m.get("reasoning"):
        efforts = [e.get("id") for e in m["reasoning"].get("efforts", []) if e.get("id")]
        if efforts and sel.get("reasoningEffort") not in efforts:
            sel["reasoningEffort"] = m["reasoning"].get("defaultEffort") or efforts[0]
    save_selection(sel)
    if STATE.exists():
        try:
            apply_selection(json.loads(STATE.read_text()).get("sessionId", ""), sel)
        except Exception:
            pass
    return selection()


def cycle_effort() -> dict:
    sel = selection()
    cat = catalog()
    model_obj = None
    for group, model in _all_models(cat):
        if group.get("id") == sel["provider"] and model.get("id") == sel["model"]:
            model_obj = model
            break
    if not model_obj or not model_obj.get("reasoning"):
        return sel
    efforts = [e.get("id") for e in model_obj["reasoning"].get("efforts", []) if e.get("id")]
    if not efforts:
        return sel
    try:
        idx = (efforts.index(sel.get("reasoningEffort")) + 1) % len(efforts)
    except ValueError:
        idx = 0
    sel["reasoningEffort"] = efforts[idx]
    save_selection(sel)
    if STATE.exists():
        try:
            apply_selection(json.loads(STATE.read_text()).get("sessionId", ""), sel)
        except Exception:
            pass
    return selection()


def send(mode: str, message: str, timeout: float = 180.0, new: bool = False, cwd: str | None = None):
    state = {}
    if STATE.exists() and not new:
        try:
            state = json.loads(STATE.read_text())
        except Exception:
            state = {}
    workdir = cwd or state.get("cwd") or str(DEFAULT_CWD)
    sid = state.get("sessionId") if state.get("mode") == mode else None
    if new or not sid:
        sid = create_session(mode, workdir)
        state = {"sessionId": sid, "mode": mode, "cwd": workdir, "lastEndSeq": -1}
    else:
        state["mode"] = mode
        state["cwd"] = workdir
    try:
        apply_selection(sid)
    except Exception:
        pass
    since_end = int(state.get("lastEndSeq", -1))
    request_id = str(uuid.uuid4())
    rpc("session/prompt", {
        "request": {
            "sessionId": sid,
            "content": [{"type": "text", "text": message}],
            "mode": "queue",
            "requestId": request_id,
        }
    })
    STATE.parent.mkdir(parents=True, exist_ok=True)
    state["sessionId"] = sid
    state["lastRequestId"] = request_id
    STATE.write_text(json.dumps(state, ensure_ascii=False))
    os.chmod(STATE, 0o600)
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        try:
            records = _events(sid)
            turn = _latest_turn(records, since_end)
            if turn:
                end_seq, text, reasoning, reason = turn
                state["lastEndSeq"] = end_seq
                STATE.write_text(json.dumps(state, ensure_ascii=False))
                if reason.get("kind") != "completed":
                    raise DshError(f"DSH turn ended: {reason}")
                return {
                    "sessionId": sid, "mode": mode, "text": text,
                    "reasoning": reasoning, "reason": reason,
                    "endSeq": end_seq,
                }
        except DshError as exc:
            last_error = str(exc)
        time.sleep(1.5)
    raise DshError(f"DSH did not finish within {timeout:g}s"
                   + (f" ({last_error})" if last_error else ""))


def _state_session() -> str | None:
    try:
        state = json.loads(STATE.read_text())
        return state.get("sessionId")
    except Exception:
        return None


def cancel_session(session_id: str | None = None) -> dict:
    sid = session_id or _state_session()
    if not sid:
        raise DshError("no panel AI DSH session")
    value = rpc("session/cancel", {"request": {"sessionId": sid}})
    return {"sessionId": sid, "cancel": value}


def pull_latest(session_id: str | None = None, max_messages: int = 200) -> dict:
    sid = session_id or _state_session()
    if not sid:
        raise DshError("no panel AI DSH session")
    try:
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
    except Exception:
        state = {}
    since = int(state.get("lastEndSeq", -1))
    records = _events(sid, max_messages)
    text = reasoning = ""
    reason = {}
    turn = _latest_turn(records, since)
    if turn is not None:
        end_seq, text, reasoning, reason = turn
        # Mark this turn as consumed so a future prompt does not re-read it.
        state["lastEndSeq"] = end_seq
        if state:
            try:
                STATE.write_text(json.dumps(state, ensure_ascii=False))
                os.chmod(STATE, 0o600)
            except Exception:
                pass
    else:
        # Turn is still running: return only messages from after the last turn.
        for rec in reversed(records):
            event = rec.get("event") or {}
            seq = event.get("seq")
            if event.get("type") == "assistant/message" and isinstance(seq, int) and seq > since:
                text, reasoning = _assistant_text(event.get("data") or {})
                if text or reasoning:
                    break
    return {
        "sessionId": sid,
        "text": text,
        "reasoning": reasoning,
        "reason": reason,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("send")
    sp.add_argument("--mode", choices=MODES, default="standard")
    sp.add_argument("--message")
    sp.add_argument("--timeout", type=float, default=180.0)
    sp.add_argument("--new", action="store_true")
    sp.add_argument("--cwd")
    sub.add_parser("new").add_argument("--mode", choices=MODES, default="standard")
    sub.add_parser("model-catalog")
    sub.add_parser("selection")
    sub.add_parser("next-model")
    sub.add_parser("next-effort")
    sub.add_parser("status")
    sub.add_parser("clear")
    cp = sub.add_parser("cancel")
    cp.add_argument("--session-id")
    pp = sub.add_parser("pull")
    pp.add_argument("--session-id")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "send":
            message = args.message
            if message is None:
                message = sys.stdin.read()
            if not message.strip():
                raise DshError("empty message")
            out = send(args.mode, message, args.timeout, args.new, args.cwd)
            print(json.dumps(out, ensure_ascii=False))
        elif args.cmd == "model-catalog":
            print(json.dumps(catalog(), ensure_ascii=False))
        elif args.cmd == "selection":
            print(json.dumps(selection(), ensure_ascii=False))
        elif args.cmd == "next-model":
            print(json.dumps(cycle_model(), ensure_ascii=False))
        elif args.cmd == "next-effort":
            print(json.dumps(cycle_effort(), ensure_ascii=False))
        elif args.cmd == "new":
            sid = create_session(args.mode, str(DEFAULT_CWD))
            try:
                apply_selection(sid)
            except Exception:
                pass
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps({"sessionId": sid, "mode": args.mode, "cwd": str(DEFAULT_CWD), "lastEndSeq": -1}))
            os.chmod(STATE, 0o600)
            print(json.dumps({"sessionId": sid, "mode": args.mode}))
        elif args.cmd == "status":
            st = json.loads(STATE.read_text()) if STATE.exists() else {}
            print(json.dumps(st))
        elif args.cmd == "clear":
            if STATE.exists():
                STATE.unlink()
            print(json.dumps({"cleared": True}))
        elif args.cmd == "cancel":
            print(json.dumps(cancel_session(args.session_id), ensure_ascii=False))
        elif args.cmd == "pull":
            print(json.dumps(pull_latest(args.session_id), ensure_ascii=False))
    except Exception as exc:
        print(f"DSH bridge: {exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
