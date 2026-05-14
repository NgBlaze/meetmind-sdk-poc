"""LiveKit room demo — joins a LiveKit room as MeetMind agent."""

from __future__ import annotations


def run(
    room: str,
    identity: str = "meetmind-agent",
    no_tts: bool = False,
) -> int:
    from meetmind import MeetMindSDK
    from meetmind.audio.livekit_connector import LiveKitConnector

    sdk = MeetMindSDK()
    s = sdk.settings

    if not s.livekit_url or not s.livekit_api_key or not s.livekit_api_secret:
        print(
            "[livekit] ERROR: set LIVEKIT_URL, LIVEKIT_API_KEY, and "
            "LIVEKIT_API_SECRET in .env"
        )
        return 1

    connector = LiveKitConnector(
        room_name=room,
        participant_identity=identity,
    )

    if not no_tts and s.tts_enabled:
        try:
            from meetmind.output.livekit_tts_channel import LiveKitTTSChannel

            sdk.output.add_channel(LiveKitTTSChannel(connector))
            print("[livekit] TTS replies will be published as audio to the room")
        except Exception as e:
            print(f"[livekit] TTS unavailable: {e} — continuing text-only")

    sdk.attach_connector(connector)
    print(f"[livekit] joining room={room} as identity={identity}")
    print("[livekit] listening to participants. Ctrl+C to stop.")
    sdk.run()
    return 0
