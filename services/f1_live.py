import asyncio
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Awaitable, Callable
from urllib.parse import quote
import aiohttp
import discord
from config import F1_LIVE_BASE

RECORD_SEP = "\x1e"

FLAG_STYLES = {
    "YELLOW": ("Yellow Flag", "🟡", discord.Color.from_rgb(255, 200, 0), False),
    "DOUBLE YELLOW": ("Double Yellow Flag", "🟡🟡", discord.Color.from_rgb(255, 140, 0), True),
    "RED": ("Red Flag", "🔴", discord.Color.red(), True),
    "SAFETY CAR": ("Safety Car", "🚗", discord.Color.from_rgb(255, 140, 0), True),
    "VIRTUAL SAFETY CAR": ("Virtual Safety Car (VSC)", "🟡", discord.Color.from_rgb(230, 190, 0), True),
    "CLEAR": ("Track Clear", "✅", discord.Color.green(), False),
}


@dataclass
class RaceControlFlag:
    kind: str
    label: str
    emoji: str
    color: discord.Color
    should_mention: bool
    message: str
    utc_str: str
    lap: int | None
    driver_number: str | None
    scope: str


def _parse_utc(utc_str: str) -> datetime | None:
    if not utc_str:
        return None
    try:
        normalized = utc_str.replace("Z", "")
        if "." in normalized:
            normalized = normalized.split(".")[0]
        return datetime.fromisoformat(normalized).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def classify_race_control_event(raw: dict) -> RaceControlFlag | None:
    category = raw.get("Category", "")
    flag = (raw.get("Flag") or "").upper()
    message = raw.get("Message", "")
    mode = (raw.get("Mode") or "").upper()

    kind: str | None = None
    if flag in FLAG_STYLES:
        kind = flag
    elif category == "SafetyCar":
        if "VSC" in mode or "VIRTUAL" in message.upper():
            kind = "VIRTUAL SAFETY CAR"
        else:
            kind = "SAFETY CAR"

    if not kind:
        return None

    label, emoji, color, should_mention = FLAG_STYLES[kind]
    if category == "SafetyCar" and (raw.get("Status") or "").upper() == "ENDING":
        should_mention = False

    return RaceControlFlag(
        kind=kind,
        label=label,
        emoji=emoji,
        color=color,
        should_mention=should_mention,
        message=message,
        utc_str=raw.get("Utc", ""),
        lap=raw.get("Lap"),
        driver_number=raw.get("RacingNumber") or raw.get("DriverNumber"),
        scope=raw.get("Scope", ""),
    )


class F1SignalRClient:
    """Connects to Formula 1's official SignalR Core WebSocket for real-time race control events."""

    def __init__(
        self,
        http: aiohttp.ClientSession,
        on_flag: Callable[[RaceControlFlag], Awaitable[None]],
    ):
        self.http = http
        self.on_flag = on_flag
        self.session_key: str | None = None
        self.notified_keys: set[str] = set()
        self._session_ended = False

    def _event_key(self, raw: dict, kind: str) -> str:
        return f"{self.session_key}|{raw.get('Utc', '')}|{kind}|{raw.get('Message', '')}"

    def _update_session_info(self, info: dict) -> None:
        key = info.get("Key")
        if key is not None and str(key) != self.session_key:
            self.session_key = str(key)
            self.notified_keys.clear()
        status = info.get("SessionStatus", "")
        self._session_ended = status in ("Finalised", "Ends")

    async def _handle_messages(self, messages: list | dict, is_snapshot: bool = False) -> None:
        items = list(messages.values()) if isinstance(messages, dict) else messages
        now = datetime.now(timezone.utc)

        for raw in items:
            if not isinstance(raw, dict):
                continue
            classified = classify_race_control_event(raw)
            if not classified:
                continue

            key = self._event_key(raw, classified.kind)
            if key in self.notified_keys:
                continue
            self.notified_keys.add(key)

            # On initial connect, skip already-finished sessions and stale history older than 3 min.
            if is_snapshot:
                if self._session_ended:
                    continue
                event_dt = _parse_utc(classified.utc_str)
                if not event_dt or (now - event_dt).total_seconds() > 180:
                    continue

            await self.on_flag(classified)

    async def _process_frame(self, ws: aiohttp.ClientWebSocketResponse, raw_text: str) -> None:
        for chunk in raw_text.split(RECORD_SEP):
            chunk = chunk.strip()
            if not chunk:
                continue
            try:
                packet = json.loads(chunk)
            except json.JSONDecodeError:
                continue

            msg_type = packet.get("type")
            if msg_type == 6:
                await ws.send_str(json.dumps({"type": 6}) + RECORD_SEP)
            elif msg_type == 3:
                result = packet.get("result") or {}
                if "SessionInfo" in result and isinstance(result["SessionInfo"], dict):
                    self._update_session_info(result["SessionInfo"])
                rc = result.get("RaceControlMessages", {})
                if isinstance(rc, dict) and "Messages" in rc:
                    await self._handle_messages(rc["Messages"], is_snapshot=True)
            elif msg_type == 1 and packet.get("target") == "feed":
                args = packet.get("arguments") or []
                if len(args) < 2:
                    continue
                topic, data = args[0], args[1]
                if topic == "SessionInfo" and isinstance(data, dict):
                    self._update_session_info(data)
                elif topic == "RaceControlMessages" and isinstance(data, dict) and "Messages" in data:
                    await self._handle_messages(data["Messages"], is_snapshot=False)

    async def _negotiate(self) -> str:
        url = f"{F1_LIVE_BASE}/negotiate?negotiateVersion=1"
        async with self.http.post(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            resp.raise_for_status()
            data = await resp.json()
        return data["connectionToken"]

    async def listen_until_stopped(self, should_continue: Callable[[], bool]) -> None:
        backoff = 5
        while should_continue():
            try:
                token = await self._negotiate()
                ws_url = f"{F1_LIVE_BASE.replace('https://', 'wss://')}?id={quote(token, safe='')}"
                async with self.http.ws_connect(ws_url, heartbeat=30, timeout=15) as ws:
                    await ws.send_str(json.dumps({"protocol": "json", "version": 1}) + RECORD_SEP)
                    await ws.receive_str(timeout=10)

                    sub_payload = {
                        "arguments": [["RaceControlMessages", "TrackStatus", "SessionInfo"]],
                        "invocationId": "1",
                        "target": "Subscribe",
                        "type": 1,
                    }
                    await ws.send_str(json.dumps(sub_payload) + RECORD_SEP)
                    backoff = 5
                    print("[F1 Live] Connected to Formula 1 SignalR Core stream")

                    while should_continue():
                        try:
                            msg = await ws.receive(timeout=30)
                        except asyncio.TimeoutError:
                            continue

                        if msg.type == aiohttp.WSMsgType.TEXT:
                            await self._process_frame(ws, msg.data)
                        elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                print(f"[F1 Live] Stream error: {exc}. Reconnecting in {backoff}s")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)
