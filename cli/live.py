"""Live mic demo — captures mic(s), runs STT + VAD + wake word into the SDK."""

from __future__ import annotations

from pathlib import Path

from meetmind import MeetMindSDK


def run(
    voice_path: str | None = None,
    no_tts: bool = False,
    devices: list[int | str] | None = None,
) -> int:
    from meetmind.audio.connector import LocalConnector

    sdk = MeetMindSDK()
    tts = None

    if not no_tts:
        try:
            from meetmind.output.tts_channel import TTSChannel

            engine = sdk.settings.tts_engine.lower()
            if engine == "elevenlabs" and sdk.settings.elevenlabs_api_key:
                from meetmind.audio.elevenlabs_tts import ElevenLabsTTS
                tts = ElevenLabsTTS(sdk.settings)
                print("[live] TTS enabled (engine=elevenlabs)")
            else:
                from meetmind.audio.tts import PiperTTS
                vpath = voice_path or _default_voice()
                tts = PiperTTS(sdk.settings, voice_path=vpath)
                print(f"[live] TTS enabled (engine=piper, voice={vpath})")

            sdk.output.add_channel(TTSChannel(tts))
        except Exception as e:
            print(f"[live] TTS unavailable: {e} — continuing text-only")

    if devices and len(devices) > 1:
        connector = LocalConnector.from_multi_mic(devices)
        print(f"[live] capturing from {len(devices)} devices: {devices}")
    elif devices and len(devices) == 1:
        connector = LocalConnector.from_mic(device=devices[0])
        print(f"[live] capturing from device {devices[0]}")
    else:
        connector = LocalConnector.from_mic()
        print("[live] capturing from default mic")

    if tts is not None:
        connector._tts = tts
    sdk.attach_connector(connector)
    print("[live] listening. Speak, pause, or say the wake word. Ctrl+C to stop.")
    sdk.run()
    return 0


def _default_voice() -> str | None:
    candidates = [
        Path("./data/piper/en_US-lessac-high.onnx"),
        Path("./data/piper/en_US-amy-medium.onnx"),
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return None
