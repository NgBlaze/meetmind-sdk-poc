"""Vexa meeting bot — sends a Vexa bot to a meeting URL."""

from __future__ import annotations


def run(
    meeting_url: str,
    bot_name: str = "MeetMind",
    no_tts: bool = False,
) -> int:
    from meetmind import MeetMindSDK
    from meetmind.audio.vexa_connector import VexaConnector

    sdk = MeetMindSDK()
    s = sdk.settings

    if not s.vexa_api_key:
        print(
            "[vexa] ERROR: set VEXA_API_KEY in .env\n"
            "  Self-hosted: create via admin API\n"
            "  Hosted: get from https://vexa.ai/account"
        )
        return 1

    connector = VexaConnector(
        meeting_url=meeting_url,
        bot_name=bot_name,
    )

    if not no_tts:
        try:
            from meetmind.output.vexa_tts_channel import VexaTTSChannel

            sdk.output.add_channel(VexaTTSChannel(connector))
            print("[vexa] TTS replies will be spoken into the meeting")
        except Exception as e:
            print(f"[vexa] TTS channel failed: {e} — continuing text-only")

    sdk.attach_connector(connector)
    print(f"[vexa] sending bot '{bot_name}' to {meeting_url}")
    print(f"[vexa] API base: {s.vexa_api_base}")
    print("[vexa] Ctrl+C to stop.")
    sdk.run()
    return 0
