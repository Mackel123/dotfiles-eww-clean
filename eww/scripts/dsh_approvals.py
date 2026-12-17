#!/usr/bin/env python3
"""Forward DSH approval/request waterfalls for the active Eww Session.

Uses the Gateway WebSocket (`/api/remote.mux` -> `$events`) and answers
through `$events/result`. The Eww AI panel polls `current.json` and writes
`answer-<eventId>` files; the Web UI remains a normal fallback answerer.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path

import websockets.sync.client

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dsh_bridge  # noqa: E402

STATE = Path.home() / ".cache/eww-dsh-chat.json"
DIR = Path.home() / ".cache/eww-dsh-approvals"
CURRENT = DIR / "current.json"
LOG = Path.home() / ".cache/eww-dsh-approvals.log"


def log(message: str) -> None:
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {message}\n")
    except OSError:
        pass


def current_session() -> str:
    try:
        return str(json.loads(STATE.read_text()).get("sessionId") or "")
    except Exception:
        return ""


def cookie_header(jar) -> str:
    parts = []
    for cookie in jar:
        parts.append(f"{cookie.name}={cookie.value}")
    return "; ".join(parts)


def send_result(client_id: str, event_id: str, outcome: dict) -> None:
    try:
        dsh_bridge.rpc("$events/result", {
            "clientId": client_id,
            "eventId": event_id,
            "outcome": outcome,
        })
    except Exception as exc:
        log(f"result {event_id} failed: {exc}")


def wait_answer(client_id: str, event_id: str, agent_id: str, request: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    record = {
        "eventId": event_id,
        "clientId": client_id,
        "agentId": agent_id,
        "sessionId": current_session(),
        "toolName": request.get("toolName", ""),
        "reason": request.get("reason", ""),
        "displayReason": request.get("displayReason", ""),
        "reasonZh": (request.get("displayReason") or {}).get("zh", "") if isinstance(request.get("displayReason"), dict) else "",
        "reasonEn": (request.get("displayReason") or {}).get("en", "") if isinstance(request.get("displayReason"), dict) else "",
        "callId": request.get("callId", ""),
        "createdAt": time.time(),
    }
    try:
        CURRENT.write_text(json.dumps(record, ensure_ascii=False))
        os.chmod(CURRENT, 0o600)
    except OSError as exc:
        log(f"cannot write current: {exc}")
        send_result(client_id, event_id, {"kind": "next"})
        return
    answer = DIR / f"answer-{event_id}"
    deadline = time.monotonic() + 600
    decision = None
    log(f"waiting answer {event_id}")
    while time.monotonic() < deadline:
        if answer.exists():
            try:
                decision = answer.read_text().strip()
            except OSError:
                pass
            break
        time.sleep(0.4)
    if decision in ("allowed-once", "rejected"):
        log(f"answer {event_id} {decision}")
        send_result(client_id, event_id, {"kind": "result", "value": decision})
    else:
        # Leave the request to the DSH Web UI rather than silently approving.
        send_result(client_id, event_id, {"kind": "next"})
    for p in (CURRENT, answer):
        try:
            if p == CURRENT:
                # Only clear if it still describes this event.
                try:
                    if json.loads(CURRENT.read_text()).get("eventId") != event_id:
                        continue
                except Exception:
                    pass
            p.unlink(missing_ok=True)
        except OSError:
            pass


def run() -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    uri = None
    while True:
        try:
            base, jar = dsh_bridge._auth()
            ws_base = base.replace("http://", "ws://", 1).replace("https://", "wss://", 1)
            uri = f"{ws_base}/api/remote.mux"
            headers = {
                "Cookie": cookie_header(jar),
                "Origin": base,
            }
            with websockets.sync.client.connect(
                uri, additional_headers=headers, open_timeout=10, max_size=None
            ) as ws:
                stream_id = str(uuid.uuid4())
                ws.send(json.dumps({
                    "type": "open",
                    "streamId": stream_id,
                    "endpoint": "$events",
                    "payload": {"args": {}},
                }))
                log("connected")
                for raw in ws:
                    try:
                        outer = json.loads(raw)
                    except Exception:
                        continue
                    if outer.get("type") != "item" or outer.get("streamId") != stream_id:
                        continue
                    frame = outer.get("value")
                    if not isinstance(frame, dict):
                        continue
                    if frame.get("type") == "ready":
                        ready_client[0] = str(frame.get("clientId") or "")
                        log(f"ready client={ready_client[0]}")
                    elif frame.get("type") == "waterfall":
                        event = frame.get("event")
                        log(f"waterfall event={event} agent={frame.get('agentId')} id={frame.get('eventId')}")
                        event_id = str(frame.get("eventId") or "")
                        agent_id = str(frame.get("agentId") or "")
                        client_id = ""
                        # client id is in ready; it stays fixed for this stream.
                        # Recover it from the current ready frame stored below.
                        client_id = ready_client[0]
                        if event == "approval/request" and agent_id == current_session():
                            log(f"approval {event_id} {agent_id}")
                            threading.Thread(
                                target=wait_answer,
                                args=(client_id, event_id, agent_id, frame.get("request") or {}),
                                daemon=True,
                            ).start()
                        else:
                            # Not ours; let the DSH Web UI (or another answerer) answer.
                            send_result(client_id, event_id, {"kind": "next"})
                    elif frame.get("type") == "cancel":
                        event_id = str(frame.get("eventId") or "")
                        log(f"cancel {event_id}")
                        try:
                            if CURRENT.exists() and json.loads(CURRENT.read_text()).get("eventId") == event_id:
                                CURRENT.unlink(missing_ok=True)
                        except Exception:
                            pass
        except Exception as exc:
            log(f"connection error: {exc}")
            time.sleep(2)
        finally:
            time.sleep(1)


# Shared ready client id for the current WebSocket generation.
ready_client = [""]


def main():
    run()


if __name__ == "__main__":
    main()
