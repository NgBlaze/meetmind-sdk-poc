"""RecallConnector — sends a Recall.ai bot to a meeting, receives real-time
transcripts via webhooks or polling, and publishes TTS replies back via the
Output Media API.

Replaces LiveKitConnector for real Google Meet / Zoom / Teams meetings
without self-hosted WebRTC infrastructure.

Supports two transcript delivery modes:
  - webhook: Recall pushes transcripts to a public URL (requires ngrok)
  - polling: Connector polls GET /bot/{id}/transcript/ every N seconds (no ngrok)
"""

from __future__ import annotations

import asyncio
import base64
import io
import re
import subprocess
import threading
import time
from typing import Any

from meetmind.logging_setup import get_logger
from meetmind.types import Message


class RecallConnector:
    """Connector that bridges a Recall.ai meeting bot to the MeetMind SDK.

    Data flow:
        Recall bot in meeting → real-time transcript webhooks → SDK.ingest_sync()
        SDK reply → Piper TTS → MP3 → base64 → Output Media API → bot speaks
    """

    def __init__(
        self,
        *,
        meeting_url: str,
        bot_name: str = "MeetMind",
        auto_trigger_s: float = 10.0,
        poll_mode: bool = False,
        poll_interval_s: float = 2.0,
    ):
        self.meeting_url = meeting_url
        self.bot_name = bot_name
        self.auto_trigger_s = auto_trigger_s
        self.poll_mode = poll_mode
        self.poll_interval_s = poll_interval_s
        self.log = get_logger("meetmind.recall")
        self._sdk: Any = None
        self._session_id: str | None = None
        self._bot_id: str | None = None
        self._tts = None
        self._busy = False
        self._speech_start: float | None = None
        self._last_auto_trigger: float = 0.0
        self._running = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server_task: asyncio.Task | None = None
        self._seen_transcript_ids: set[str] = set()
        self._recording_id: str | None = None
        self._failed_urls: set[str] = set()
        self._tunnel_proc: subprocess.Popen | None = None
        self._tunnel_url: str | None = None

    # ------------------------------------------------------------------
    # Recall.ai API helpers
    # ------------------------------------------------------------------

    def _recall_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Token {self._sdk.settings.recall_api_key}",
            "Content-Type": "application/json",
        }

    def _recall_base(self) -> str:
        region = self._sdk.settings.recall_region
        return f"https://{region}.recall.ai/api/v1"

    async def _create_bot(self) -> str:
        """Create a Recall bot and send it to the meeting.  Returns bot id."""
        import aiohttp

        webhook_base = self._tunnel_url or self._sdk.settings.recall_webhook_url

        body: dict[str, Any] = {
            "meeting_url": self.meeting_url,
            "bot_name": self.bot_name,
            # Enable audio output so the bot can speak via Output Media API
            "automatic_audio_output": {
                "in_call_recording": {
                    "data": {
                        "kind": "mp3",
                        "b64_data": self._silent_mp3_b64(),
                    },
                },
            },
            "recording_config": {
                "transcript": {
                    "provider": {
                        "meeting_captions": {},
                    },
                },
            },
            "chat": {
                "on_bot_join": {
                    "send_to": "everyone",
                    "message": "📝 MeetMind is listening. I'll take notes and answer questions.",
                },
            },
        }

        # Include webhook-based realtime endpoint for live transcript delivery
        if webhook_base:
            rt_url = f"{webhook_base.rstrip('/')}/webhook/recall"
            body["recording_config"]["realtime_endpoints"] = [
                {
                    "type": "webhook",
                    "url": rt_url,
                    "events": ["transcript.data", "transcript.partial_data"],
                },
            ]
            self.log.info("realtime endpoint: %s", rt_url)

        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{self._recall_base()}/bot/",
                json=body,
                headers=self._recall_headers(),
            ) as resp:
                if resp.status >= 400:
                    error_text = await resp.text()
                    self.log.error("bot creation failed (%d): %s", resp.status, error_text)
                    raise RuntimeError(f"Recall bot creation failed ({resp.status}): {error_text}")
                data = await resp.json()
                bot_id = data["id"]
                # Store recording ID for transcript polling
                recordings = data.get("recordings", [])
                if recordings:
                    self._recording_id = recordings[0].get("id")
                    self.log.info("recording id: %s", self._recording_id)
                self.log.info("recall bot created: %s", bot_id)
                return bot_id

    async def _send_output_media(self, mp3_b64: str) -> None:
        """Send MP3 audio to the meeting via Output Media API."""
        import aiohttp

        if not self._bot_id:
            self.log.warning("no bot_id — cannot send output media")
            return

        body = {"kind": "mp3", "b64_data": mp3_b64}
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{self._recall_base()}/bot/{self._bot_id}/output_media/",
                json=body,
                headers=self._recall_headers(),
            ) as resp:
                if resp.status >= 400:
                    text = await resp.text()
                    self.log.error("output_media failed (%d): %s", resp.status, text)
                else:
                    self.log.info("output_media sent (%d bytes b64)", len(mp3_b64))

    async def _send_chat_message(self, text: str) -> None:
        """Send a text chat message into the meeting."""
        import aiohttp

        if not self._bot_id:
            return

        # Google Meet has a 500 char limit
        message = text[:500]
        body = {"message": message}
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{self._recall_base()}/bot/{self._bot_id}/send_chat_message/",
                json=body,
                headers=self._recall_headers(),
            ) as resp:
                if resp.status >= 400:
                    err = await resp.text()
                    self.log.error("send_chat_message failed (%d): %s", resp.status, err)

    # ------------------------------------------------------------------
    # TTS synthesis → MP3 → base64
    # ------------------------------------------------------------------

    def _synthesize_mp3_b64(self, text: str) -> str:
        """Synthesize text via Piper TTS and return base64-encoded MP3."""
        import numpy as np

        if self._tts is None:
            from meetmind.audio.tts import PiperTTS
            self._tts = PiperTTS(
                self._sdk.settings,
                voice_path=self._sdk.settings.tts_voice_path,
            )
        self._tts._ensure_voice()

        # Collect raw PCM from Piper
        chunks: list[np.ndarray] = []
        for chunk in self._tts._voice.synthesize(text):
            chunks.append(np.frombuffer(chunk.audio_int16_bytes, dtype=np.int16))

        if not chunks:
            return self._silent_mp3_b64()

        pcm = np.concatenate(chunks)
        piper_rate = self._tts._voice.config.sample_rate

        # Encode to MP3 via pydub (WAV → MP3)
        from pydub import AudioSegment

        wav_buf = io.BytesIO()
        import wave

        with wave.open(wav_buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)  # 16-bit
            wf.setframerate(piper_rate)
            wf.writeframes(pcm.tobytes())

        wav_buf.seek(0)
        audio_seg = AudioSegment.from_wav(wav_buf)
        mp3_buf = io.BytesIO()
        audio_seg.export(mp3_buf, format="mp3", bitrate="64k")
        mp3_bytes = mp3_buf.getvalue()
        return base64.b64encode(mp3_bytes).decode("ascii")

    @staticmethod
    def _silent_mp3_b64() -> str:
        """Return a minimal silent MP3 frame (base64)."""
        # Minimal valid MP3 frame: MPEG1, Layer 3, 128kbps, 44100Hz, mono, ~0.026s
        silent = (
            b"\xff\xfb\x90\x00\x00\x00\x00\x00"
            b"\x00\x00\x00\x00\x00\x00\x00\x00"
            b"\x00\x00\x00\x00\x00\x00\x00\x00"
            b"\x00\x00\x00\x00\x00\x00\x00\x00"
            b"\x00\x00\x00\x00"
        )
        return base64.b64encode(silent).decode("ascii")

    async def publish_tts_reply(self, text: str) -> None:
        """Synthesize TTS and send audio to the meeting (runs synthesis off event loop)."""
        if self._busy:
            self.log.info("dropping TTS (busy)")
            return
        self._busy = True
        try:
            loop = asyncio.get_running_loop()
            mp3_b64 = await loop.run_in_executor(None, self._synthesize_mp3_b64, text)
            await self._send_output_media(mp3_b64)
        except Exception:
            self.log.exception("TTS publish failed")
        finally:
            self._busy = False

    # ------------------------------------------------------------------
    # Webhook URL helper
    # ------------------------------------------------------------------

    def _webhook_url(self, path: str) -> str:
        base = self._sdk.settings.recall_webhook_url
        return f"{base.rstrip('/')}{path}"

    # ------------------------------------------------------------------
    # Transcript processing (called from webhook handler)
    # ------------------------------------------------------------------

    def on_transcript(self, speaker: str, text: str) -> None:
        """Process an incoming real-time transcript from Recall webhook."""
        if not self._sdk or not self._session_id:
            return

        now = time.monotonic()

        if self._speech_start is None:
            self._speech_start = now

        self.log.info("transcript [%s]: %s", speaker, text[:80])
        msg = Message(session_id=self._session_id, speaker=speaker, text=text)

        # Run SDK ingest in a thread to avoid blocking the webhook handler
        threading.Thread(
            target=self._ingest_with_auto_trigger,
            args=(msg, now),
            daemon=True,
        ).start()

    def _ingest_with_auto_trigger(self, msg: Message, now: float) -> None:
        self._sdk.ingest_sync(msg)

        # Auto-trigger fallback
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
    # Auto-tunnel via localhost.run (free, no install)
    # ------------------------------------------------------------------

    async def _start_tunnel(self, port: int) -> str | None:
        """Start an SSH tunnel via localhost.run and return the public URL.

        localhost.run is free and needs no signup — just SSH.
        Falls back to serveo.net if localhost.run fails.
        """
        for host in ("localhost.run",):
            url = await self._try_tunnel(host, port)
            if url:
                return url
        return None

    async def _try_tunnel(self, host: str, port: int) -> str | None:
        """Try to open an SSH tunnel to the given host."""
        self.log.info("starting tunnel via %s (port %d)...", host, port)
        try:
            proc = await asyncio.create_subprocess_exec(
                "ssh",
                "-o", "StrictHostKeyChecking=no",
                "-o", "ServerAliveInterval=30",
                "-R", f"80:localhost:{port}",
                f"nokey@{host}",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                stdin=asyncio.subprocess.DEVNULL,
            )
        except FileNotFoundError:
            self.log.warning("ssh not found — cannot create tunnel")
            return None

        # Read output lines looking for the public URL (up to 15s)
        url = None
        try:
            deadline = asyncio.get_event_loop().time() + 15
            while asyncio.get_event_loop().time() < deadline:
                try:
                    line_bytes = await asyncio.wait_for(
                        proc.stdout.readline(), timeout=2.0
                    )
                except asyncio.TimeoutError:
                    continue
                if not line_bytes:
                    break
                line = line_bytes.decode("utf-8", errors="replace").strip()
                self.log.debug("tunnel: %s", line)
                # localhost.run outputs a URL like https://xxxx.lhr.life
                # Skip social media / marketing URLs
                if "twitter.com" in line or "github.com" in line:
                    continue
                match = re.search(r"(https://[a-z0-9]+\.[a-z0-9.]+\.life[^\s]*)", line)
                if not match:
                    # Also try generic https:// that look like tunnel URLs
                    match = re.search(r"(https://[a-z0-9]+-[a-z0-9-]+\.[^\s]+)", line)
                if match:
                    url = match.group(1).rstrip("/").rstrip("]").rstrip(")")
                    break
        except Exception:
            self.log.exception("tunnel read error")

        if url:
            self._tunnel_proc = proc
            self.log.info("tunnel active: %s → localhost:%d", url, port)
            return url

        # Failed — kill process
        try:
            proc.kill()
        except Exception:
            pass
        self.log.warning("tunnel via %s failed — no URL found", host)
        return None

    def _stop_tunnel(self) -> None:
        """Kill the SSH tunnel subprocess if running."""
        if self._tunnel_proc:
            try:
                self._tunnel_proc.kill()
            except Exception:
                pass
            self._tunnel_proc = None
            self.log.info("tunnel stopped")

    # ------------------------------------------------------------------
    # Webhook server (aiohttp)
    # ------------------------------------------------------------------

    async def _start_webhook_server(self) -> None:
        """Start an aiohttp server to receive Recall.ai webhooks."""
        from aiohttp import web

        app = web.Application()
        app.router.add_post("/webhook/recall", self._handle_recall_webhook)
        app.router.add_get("/healthz", self._handle_healthz)

        port = self._sdk.settings.recall_webhook_port
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", port)
        await site.start()
        self.log.info("webhook server listening on 0.0.0.0:%d", port)

    async def _handle_healthz(self, request: Any) -> Any:
        from aiohttp import web
        return web.json_response({"ok": True})

    async def _handle_recall_webhook(self, request: Any) -> Any:
        from aiohttp import web

        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"error": "bad json"}, status=400)

        # Return 200 immediately — process async (Recall docs requirement)
        event = payload.get("event", payload.get("type", ""))
        self.log.debug("webhook event=%s", event)

        if event in ("transcript.data", "transcript.partial_data"):
            self._process_realtime_transcript(payload)
        elif event in ("bot.status_change", "status_change"):
            data = payload.get("data", payload)
            status = data.get("status", {})
            code = status.get("code", "") if isinstance(status, dict) else status
            self.log.info("bot status: %s", code)
            if code in ("done", "fatal"):
                self.log.info("bot finished — stopping connector")
                self._running = False

        return web.json_response({"ok": True})

    def _process_realtime_transcript(self, payload: dict) -> None:
        """Process a Recall real-time transcript.data event.

        Payload shape (from Recall docs):
        {
          "event": "transcript.data",
          "data": {
            "data": {
              "words": [{"text": str, ...}],
              "participant": {"id": int, "name": str | null, ...}
            },
            ...
          }
        }
        """
        outer_data = payload.get("data", {})
        inner_data = outer_data.get("data", outer_data)

        # Extract participant name
        participant = inner_data.get("participant", {})
        if isinstance(participant, dict):
            speaker = participant.get("name") or participant.get("id", "unknown")
        else:
            speaker = str(participant) if participant else "unknown"

        # Extract text from words array
        words = inner_data.get("words", [])
        if words:
            text = " ".join(
                w.get("text", "") for w in words if isinstance(w, dict)
            ).strip()
        else:
            text = inner_data.get("text", inner_data.get("transcript", "")).strip()

        is_partial = payload.get("event") == "transcript.partial_data"

        if text:
            if is_partial:
                self.log.debug("[partial] %s: %s", speaker, text[:80])
            else:
                self.log.info("[realtime] %s: %s", speaker, text[:80])
                self.on_transcript(str(speaker), text)

    # ------------------------------------------------------------------
    # Main entry point
    # ------------------------------------------------------------------

    def run(self, sdk: Any = None) -> None:
        """Blocking entry point — called by sdk.run() or cli."""
        if sdk is not None:
            self._sdk = sdk

        s = self._sdk.settings
        if not s.recall_api_key:
            raise RuntimeError("RECALL_API_KEY not set — cannot start Recall connector")

        # Auto-select mode: try tunnel, fall back to polling
        if not s.recall_webhook_url and not self.poll_mode:
            self.log.info("no RECALL_WEBHOOK_URL — will start auto-tunnel")

        self._session_id = self._sdk.start_session(
            title=f"Recall: {self.meeting_url[:60]}",
        )
        self.log.info("session %s started", self._session_id)

        try:
            asyncio.run(self._arun())
        except KeyboardInterrupt:
            self.log.info("interrupted — cleaning up")
            self._stop_tunnel()
            if self._session_id:
                self._sdk.end_session(self._session_id)

    async def _arun(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._running = True

        # Set event loop on TTS channels
        for ch in self._sdk.output.channels:
            if hasattr(ch, "set_loop"):
                ch.set_loop(self._loop)

        # Always start webhook server (needed for realtime_endpoints)
        port = self._sdk.settings.recall_webhook_port
        await self._start_webhook_server()

        # If no webhook URL configured, start an auto-tunnel
        if not self._sdk.settings.recall_webhook_url and not self.poll_mode:
            self._tunnel_url = await self._start_tunnel(port)
            if not self._tunnel_url:
                self.log.warning("tunnel failed — falling back to polling mode")
                self.poll_mode = True

        # Create Recall bot and send it to the meeting
        self._bot_id = await self._create_bot()
        self.log.info("recall bot %s joining %s", self._bot_id, self.meeting_url)

        # Keep running until bot is done
        try:
            if self.poll_mode and not self._tunnel_url:
                await self._poll_loop()
            else:
                # Webhook/tunnel mode — just wait
                while self._running:
                    await asyncio.sleep(1)
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            self.log.info("connector stopped")
            self._stop_tunnel()
            if self._session_id:
                self._sdk.end_session(self._session_id)

    # ------------------------------------------------------------------
    # Polling mode — fetch transcripts from Recall API
    # ------------------------------------------------------------------

    async def _poll_loop(self) -> None:
        """Poll GET /bot/{id}/transcript/ for new transcript entries."""
        import aiohttp

        self.log.info("polling for transcripts every %.1fs", self.poll_interval_s)

        # Wait for bot to join the meeting first
        await self._wait_for_bot_ready()

        async with aiohttp.ClientSession() as session:
            while self._running:
                try:
                    await self._poll_transcripts(session)
                    await self._poll_bot_status(session)
                except Exception:
                    self.log.exception("poll error")
                await asyncio.sleep(self.poll_interval_s)

    async def _wait_for_bot_ready(self) -> None:
        """Wait until the bot has joined the meeting and extract recording_id."""
        import aiohttp

        self.log.info("waiting for bot to join meeting...")
        async with aiohttp.ClientSession() as session:
            for _ in range(120):  # up to ~2 min
                if not self._running:
                    return
                try:
                    async with session.get(
                        f"{self._recall_base()}/bot/{self._bot_id}/",
                        headers=self._recall_headers(),
                    ) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            status = data.get("status_changes", [])
                            current = status[-1]["code"] if status else ""
                            self.log.debug("bot status: %s", current)

                            # Capture recording_id once available
                            if not self._recording_id:
                                recordings = data.get("recordings", [])
                                if recordings:
                                    self._recording_id = recordings[0].get("id")
                                    self.log.info("recording id: %s", self._recording_id)

                            if current == "in_call_recording":
                                self.log.info("bot is in the meeting and recording ✓")
                                return
                            if current == "in_call_not_recording":
                                self.log.debug("bot in call but not recording yet…")
                                # don't return — keep waiting for recording to start
                            elif current in ("done", "fatal", "error"):
                                self.log.error("bot failed: %s", current)
                                self._running = False
                                return
                except Exception:
                    self.log.exception("status check error")
                await asyncio.sleep(2)

        self.log.warning("timed out waiting for bot to join")

    async def _poll_transcripts(self, session: Any) -> None:
        """Fetch latest transcripts via Recall transcript API.

        Re-download growing transcript artifacts each poll, tracking
        segments already seen so new speech is picked up incrementally.
        """
        if not self._recording_id:
            self.log.debug("no recording_id yet — skipping transcript poll")
            return

        # Only fetch transcripts for the current recording
        params: dict[str, Any] = {"recording": self._recording_id}

        async with session.get(
            f"{self._recall_base()}/transcript/",
            headers=self._recall_headers(),
            params=params,
        ) as resp:
            if resp.status != 200:
                self.log.debug("transcript list returned %d", resp.status)
                return
            data = await resp.json()

        results = data.get("results", [])
        self.log.debug("transcript artifacts: %d", len(results))
        if results:
            import json
            self.log.debug("first artifact: %s", json.dumps({
                "id": results[0].get("id", "")[:8],
                "status": results[0].get("status", {}).get("code", ""),
                "provider": results[0].get("provider", {}),
                "has_download_url": bool(results[0].get("data", {}).get("download_url")),
                "data_keys": list(results[0].get("data", {}).keys()),
            }))
        for artifact in results:
            transcript_id = artifact.get("id", "")
            status_code = artifact.get("status", {}).get("code", "")
            provider = artifact.get("provider", {}).get("meeting_captions")
            download_url = artifact.get("data", {}).get("download_url")

            # Skip artifacts from providers other than meeting_captions
            # (old recallai_streaming artifacts have expired S3 URLs)
            if provider is None:
                # Not a meeting_captions artifact — skip unless it has completed status
                provider_keys = list(artifact.get("provider", {}).keys())
                if transcript_id not in self._failed_urls:
                    self.log.debug("skipping non-meeting_captions artifact %s (provider=%s)", transcript_id[:8], provider_keys)
                    self._failed_urls.add(transcript_id)
                continue

            # Try inline data first (meeting_captions may provide it)
            inline_data = artifact.get("data", {}).get("data")
            if inline_data and isinstance(inline_data, list):
                self.log.debug("processing %d inline segments from %s", len(inline_data), transcript_id[:8])
                self._process_segments(transcript_id, inline_data)
                continue

            if not download_url:
                self.log.debug("transcript %s status=%s (no download_url yet)", transcript_id[:8], status_code)
                continue

            # Skip transcript IDs that have already failed
            if transcript_id in self._failed_urls:
                continue

            # Always re-download — the transcript grows during the meeting
            try:
                async with session.get(download_url) as dl_resp:
                    if dl_resp.status != 200:
                        self.log.debug("transcript download failed: %d for %s", dl_resp.status, transcript_id[:8])
                        if dl_resp.status in (403, 404):
                            self._failed_urls.add(transcript_id)
                        continue
                    transcript_data = await dl_resp.json()
            except Exception:
                self.log.debug("transcript download error for %s", transcript_id[:8])
                continue

            # Parse segments and skip already-seen ones
            segments = transcript_data if isinstance(transcript_data, list) else transcript_data.get("segments", transcript_data.get("results", []))
            self._process_segments(transcript_id, segments)

    def _process_segments(self, transcript_id: str, segments: list) -> None:
        """Extract speaker/text from transcript segments, dedup, and ingest."""
        for i, seg in enumerate(segments):
            seg_key = f"{transcript_id}-{i}-{seg.get('start_time', seg.get('start', i))}"
            if seg_key in self._seen_transcript_ids:
                continue
            self._seen_transcript_ids.add(seg_key)

            speaker = seg.get("speaker", seg.get("participant", "unknown"))
            if isinstance(speaker, dict):
                speaker = speaker.get("name", speaker.get("id", "unknown"))

            words = seg.get("words", [])
            if words:
                text = " ".join(
                    w.get("text", w.get("word", "")) for w in words if isinstance(w, dict)
                ).strip()
            else:
                text = seg.get("text", seg.get("transcript", "")).strip()

            if text:
                self.log.info("[poll] %s: %s", speaker, text[:80])
                self.on_transcript(str(speaker), text)

    async def _poll_bot_status(self, session: Any) -> None:
        """Check if bot is still in the meeting and capture recording_id."""
        async with session.get(
            f"{self._recall_base()}/bot/{self._bot_id}/",
            headers=self._recall_headers(),
        ) as resp:
            if resp.status != 200:
                return
            data = await resp.json()

        # Capture recording_id if not yet set
        if not self._recording_id:
            recordings = data.get("recordings", [])
            if recordings:
                self._recording_id = recordings[0].get("id")
                self.log.info("recording id: %s", self._recording_id)

        status_changes = data.get("status_changes", [])
        if status_changes:
            current = status_changes[-1].get("code", "")
            if current in ("done", "fatal", "error"):
                self.log.info("bot finished (status=%s) — stopping", current)
                self._running = False
