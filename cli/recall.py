"""Recall.ai meeting bot — sends a Recall bot to a meeting URL."""

from __future__ import annotations


def run(
    meeting_url: str,
    bot_name: str = "MeetMind",
    no_tts: bool = False,
    poll: bool = False,
) -> int:
    from meetmind import MeetMindSDK
    from meetmind.audio.recall_connector import RecallConnector

    sdk = MeetMindSDK()
    s = sdk.settings

    if not s.recall_api_key:
        print("[recall] ERROR: set RECALL_API_KEY in .env")
        return 1

    # Only force polling if --poll was explicitly passed
    # Without --poll and without RECALL_WEBHOOK_URL, the connector will
    # auto-start an SSH tunnel to get a public URL
    use_poll = poll

    connector = RecallConnector(
        meeting_url=meeting_url,
        bot_name=bot_name,
        poll_mode=use_poll,
    )

    if not no_tts and s.tts_enabled:
        try:
            from meetmind.output.recall_tts_channel import RecallTTSChannel

            sdk.output.add_channel(RecallTTSChannel(connector))
            print("[recall] TTS replies will be spoken into the meeting")
        except Exception as e:
            print(f"[recall] TTS unavailable: {e} — continuing text-only")

    sdk.attach_connector(connector)
    print(f"[recall] sending bot '{bot_name}' to {meeting_url}")
    if use_poll:
        print("[recall] mode: polling (no webhook/ngrok needed)")
    elif s.recall_webhook_url:
        print(f"[recall] mode: webhook ({s.recall_webhook_url})")
    else:
        print("[recall] mode: auto-tunnel (localhost.run)")
    print("[recall] Ctrl+C to stop.")
    sdk.run()
    return 0
