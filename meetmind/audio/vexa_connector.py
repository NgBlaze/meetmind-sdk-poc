"""VexaConnector — sends a Vexa bot to a meeting, receives real-time
transcripts via WebSocket, and makes the bot speak via the Interactive Bots API.

No public webhook URL needed — transcripts come over WebSocket.
TTS is handled by Vexa's built-in Piper service — just send text.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any

from meetmind.logging_setup import get_logger
from meetmind.types import Message


class VexaConnector:
    """Connector that bridges a Vexa meeting bot to the MeetMind SDK.

    Data flow:
        Vexa bot in meeting → WebSocket transcript.mutable → SDK.ingest_sync()
        SDK reply → POST /bots/{p}/{id}/speak → bot speaks in meeting
    """

    def __init__(
        self,
        *,
        meeting_url: str,
        bot_name: str = "MeetMind",
        auto_trigger_s: float = 10.0,
    ):
        self.meeting_url = meeting_url
        self.bot_name = bot_name
        self.auto_trigger_s = auto_trigger_s
        self.log = get_logger("meetmind.vexa")
        self._sdk: Any = None
        self._session_id: str | None = None
        self._platform: str | None = None
        self._native_meeting_id: str | None = None
        self._busy = False
        self._speech_start: float | None = None
        self._last_auto_trigger: float = 0.0
        self._running = False
        self._loop: asyncio.AbstractEventLoop | None = None

    # ------------------------------------------------------------------
    # Meeting URL parsing
    # ------------------------------------------------------------------

    def _parse_meeting_url(self) -> tuple[str, str, str | None]:
        """Parse a meeting URL into (platform, native_meeting_id, passcode).

        Supports:
            https://meet.google.com/abc-defg-hij
            https://teams.live.com/meet/1234567890123?p=XYZ
            https://us05web.zoom.us/j/12345678901?pwd=...
        """
        from urllib.parse import parse_qs, urlparse

        parsed = urlparse(self.meeting_url)
        host = parsed.hostname or ""
        path = parsed.path.strip("/")
        qs = parse_qs(parsed.query)

        if "meet.google.com" in host:
            # https://meet.google.com/abc-defg-hij
            native_id = path.split("/")[-1] if path else path
            return "google_meet", native_id, None

        if "teams" in host:
            # https://teams.live.com/meet/1234567890123?p=XYZ
            native_id = path.split("/")[-1] if path else path
            passcode = qs.get("p", [None])[0]
            return "teams", native_id, passcode

        if "zoom" in host:
            # https://us05web.zoom.us/j/12345678901?pwd=...
            parts = path.split("/")
            native_id = parts[-1] if parts else path
            passcode = qs.get("pwd", [None])[0]
            return "zoom", native_id, passcode

        raise ValueError(f"unsupported meeting URL: {self.meeting_url}")

    # ------------------------------------------------------------------
    # Vexa API helpers
    # ------------------------------------------------------------------

    def _api_base(self) -> str:
        return self._sdk.settings.vexa_api_base.rstrip("/")

    def _api_headers(self) -> dict[str, str]:
        return {
            "X-API-Key": self._sdk.settings.vexa_api_key,
            "Content-Type": "application/json",
        }

    async def _create_bot(self) -> None:
        """Create a Vexa bot and send it to the meeting. Retries up to 2 times."""
        import aiohttp

        platform, native_id, passcode = self._parse_meeting_url()
        self._platform = platform
        self._native_meeting_id = native_id

        body: dict[str, Any] = {
            "platform": platform,
            "native_meeting_id": native_id,
            "bot_name": self.bot_name,
            "transcribe_enabled": True,
            "transcription_tier": "realtime",
            "voice_agent_enabled": True,
        }
        if passcode:
            body["passcode"] = passcode

        last_err = None
        for attempt in range(1, 4):
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.post(
                        f"{self._api_base()}/bots",
                        json=body,
                        headers=self._api_headers(),
                    ) as resp:
                        resp_text = await resp.text()
                        self.log.info(
                            "create bot attempt %d → %d: %s",
                            attempt, resp.status, resp_text[:200],
                        )
                        if resp.status >= 400:
                            last_err = RuntimeError(
                                f"Vexa bot creation failed ({resp.status}): {resp_text}"
                            )
                            if attempt < 3:
                                self.log.warning("retrying in 3s...")
                                await asyncio.sleep(3)
                                continue
                            raise last_err
                        data = json.loads(resp_text)
                        self.log.info("vexa bot created: id=%s status=%s", data.get("id"), data.get("status"))
                        return
            except aiohttp.ClientError as e:
                last_err = e
                self.log.warning("network error on attempt %d: %s", attempt, e)
                if attempt < 3:
                    await asyncio.sleep(3)
        if last_err:
            raise RuntimeError(f"bot creation failed after 3 attempts: {last_err}")

    async def _speak(self, text: str) -> None:
        """Make the bot speak text in the meeting."""
        import aiohttp

        if not self._platform or not self._native_meeting_id:
            self.log.warning("no platform/meeting_id — cannot speak")
            return

        body = {
            "text": text,
            "provider": "openai",  # maps to Vexa's built-in Piper
            "voice": "nova",
        }

        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{self._api_base()}/bots/{self._platform}/{self._native_meeting_id}/speak",
                json=body,
                headers=self._api_headers(),
            ) as resp:
                if resp.status >= 400:
                    err = await resp.text()
                    self.log.error("speak failed (%d): %s", resp.status, err)
                else:
                    self.log.info("speak command sent (%d chars)", len(text))

    async def _send_chat(self, text: str) -> None:
        """Send a chat message into the meeting (text fallback)."""
        import aiohttp

        if not self._platform or not self._native_meeting_id:
            return

        body = {"text": text[:500]}
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{self._api_base()}/bots/{self._platform}/{self._native_meeting_id}/chat",
                json=body,
                headers=self._api_headers(),
            ) as resp:
                if resp.status >= 400:
                    err = await resp.text()
                    self.log.error("chat failed (%d): %s", resp.status, err)

    async def publish_tts_reply(self, text: str) -> None:
        """Send text to the Vexa speak endpoint (called from TTS channel)."""
        if self._busy:
            self.log.info("dropping speak (busy)")
            return
        self._busy = True
        try:
            await self._speak(text)
        except Exception:
            self.log.exception("speak failed")
        finally:
            self._busy = False

    # ------------------------------------------------------------------
    # WebSocket transcript streaming
    # ------------------------------------------------------------------

    async def _subscribe_transcripts(self) -> None:
        """Connect to Vexa WebSocket and receive real-time transcripts."""
        import aiohttp

        ws_base = self._api_base().replace("https://", "wss://").replace("http://", "ws://")
        ws_url = f"{ws_base}/ws"

        self.log.info("connecting to WebSocket: %s", ws_url)

        while self._running:
            try:
                async with aiohttp.ClientSession() as session:
                    async with session.ws_connect(
                        ws_url,
                        headers={"X-API-Key": self._sdk.settings.vexa_api_key},
                    ) as ws:
                        self.log.info("WebSocket connected")

                        # Subscribe to this meeting
                        subscribe_msg = {
                            "action": "subscribe",
                            "meetings": [
                                {
                                    "platform": self._platform,
                                    "native_id": self._native_meeting_id,
                                }
                            ],
                        }
                        await ws.send_json(subscribe_msg)
                        self.log.info("subscribed to %s/%s", self._platform, self._native_meeting_id)

                        # Start keepalive task
                        keepalive = asyncio.create_task(self._ws_keepalive(ws))

                        try:
                            async for msg in ws:
                                if msg.type == aiohttp.WSMsgType.TEXT:
                                    self._handle_ws_message(msg.data)
                                elif msg.type in (
                                    aiohttp.WSMsgType.CLOSED,
                                    aiohttp.WSMsgType.ERROR,
                                ):
                                    self.log.warning("WebSocket closed/error: %s", msg.type)
                                    break
                        finally:
                            keepalive.cancel()

            except asyncio.CancelledError:
                break
            except Exception:
                self.log.exception("WebSocket error — reconnecting in 3s")
                await asyncio.sleep(3)

    async def _ws_keepalive(self, ws: Any) -> None:
        """Send ping every 25s to keep WebSocket alive."""
        try:
            while True:
                await asyncio.sleep(25)
                await ws.send_json({"action": "ping"})
        except asyncio.CancelledError:
            pass

    def _handle_ws_message(self, raw: str) -> None:
        """Process a WebSocket message."""
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            self.log.warning("bad WS JSON: %s", raw[:100])
            return

        msg_type = data.get("type", "")
        self.log.info("WS event: %s  payload_keys=%s", msg_type, list(data.get("payload", {}).keys()) if isinstance(data.get("payload"), dict) else "n/a")

        if msg_type == "transcript.mutable":
            self._process_transcript(data)
        elif msg_type == "meeting.status":
            payload = data.get("payload", {})
            status = payload.get("status", "")
            self.log.info("meeting status: %s (full payload: %s)", status, json.dumps(payload)[:300])
            if status in ("completed", "failed"):
                self.log.info("meeting ended — stopping")
                self._running = False
        elif msg_type == "speak.completed":
            self.log.debug("speak completed")
        elif msg_type == "subscribed":
            self.log.info("subscription confirmed for meetings: %s", data.get("meetings"))
        elif msg_type == "error":
            self.log.error("WebSocket error: %s", data.get("error"))

    def _process_transcript(self, data: dict) -> None:
        """Extract segments from a transcript.mutable message and feed to SDK."""
        segments = data.get("payload", {}).get("segments", [])
        for seg in segments:
            text = seg.get("text", "").strip()
            if not text:
                continue
            speaker = seg.get("speaker", "unknown")
            self._on_transcript(speaker, text)

    # ------------------------------------------------------------------
    # Transcript → SDK pipeline
    # ------------------------------------------------------------------

    def _on_transcript(self, speaker: str, text: str) -> None:
        if not self._sdk or not self._session_id:
            return

        now = time.monotonic()

        if self._speech_start is None:
            self._speech_start = now

        self.log.info("transcript [%s]: %s", speaker, text[:80])
        msg = Message(session_id=self._session_id, speaker=speaker, text=text)

        threading.Thread(
            target=self._ingest_with_auto_trigger,
            args=(msg, now),
            daemon=True,
        ).start()

    def _ingest_with_auto_trigger(self, msg: Message, now: float) -> None:
        self._sdk.ingest_sync(msg)

        if (
            self._speech_start is not None
            and self.auto_trigger_s > 0
            and (now - self._speech_start) >= self.auto_trigger_s
            and not self._busy
            and (now - self._last_auto_trigger) >= self.auto_trigger_s
        ):
            self._last_auto_trigger = now
            self._speech_start = None
            self.log.info("auto-trigger fired after %.1fs of speech", self.auto_trigger_s)
            wake_msg = Message(
                session_id=msg.session_id,
                speaker="system",
                text="[auto-trigger: extended discussion detected — summarise or respond if relevant]",
                trigger_type="wake_word",
            )
            self._sdk.ingest_sync(wake_msg)

    def on_silence(self) -> None:
        self._speech_start = None

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def run(self, sdk: Any = None) -> None:
        """Blocking entry point — called by sdk.run() or CLI."""
        if sdk is not None:
            self._sdk = sdk

        s = self._sdk.settings
        if not s.vexa_api_key:
            raise RuntimeError(
                "VEXA_API_KEY not set — get one from vexa.ai/account "
                "or your self-hosted admin API"
            )

        self._session_id = self._sdk.start_session(
            title=f"Vexa: {self.meeting_url[:60]}",
        )
        self.log.info("session %s started", self._session_id)

        try:
            asyncio.run(self._arun())
        except KeyboardInterrupt:
            self.log.info("stopped by user")

    async def _arun(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._running = True

        # Set event loop on TTS channels
        for ch in self._sdk.output.channels:
            if hasattr(ch, "set_loop"):
                ch.set_loop(self._loop)

        # Create bot and send to meeting
        await self._create_bot()
        self.log.info("vexa bot joining %s", self.meeting_url)

        # Start WebSocket transcript subscription
        ws_task = asyncio.create_task(self._subscribe_transcripts())

        try:
            while self._running:
                await asyncio.sleep(1)
        except KeyboardInterrupt:
            self.log.info("interrupted — stopping")
        finally:
            ws_task.cancel()
            self.log.info("connector stopped")
            if self._session_id:
                self._sdk.end_session(self._session_id)
