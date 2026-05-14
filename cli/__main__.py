from __future__ import annotations

import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(prog="meetmind", description="MeetMind POC CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("devices", help="list available audio input devices")

    p_replay = sub.add_parser("replay", help="replay a JSON/WAV fixture")
    p_replay.add_argument("path")
    p_replay.add_argument("--session-id", default=None)

    p_live = sub.add_parser("live", help="live mic demo")
    p_live.add_argument("--voice", default=None, help="path to a Piper .onnx voice")
    p_live.add_argument("--no-tts", action="store_true", help="disable TTS output")
    p_live.add_argument(
        "--devices",
        nargs="+",
        metavar="ID",
        default=None,
        help="one or more audio input device IDs to capture from (see: meetmind devices)",
    )

    p_query = sub.add_parser("query", help="post-session NL query")
    p_query.add_argument("question")
    p_query.add_argument("--session-id", default=None)

    p_export = sub.add_parser("export", help="export notes")
    p_export.add_argument("--session-id", required=True)
    p_export.add_argument("--format", choices=["md", "json"], default="md")

    p_lk = sub.add_parser("livekit", help="join a LiveKit room as MeetMind agent")
    p_lk.add_argument("room", help="LiveKit room name to join")
    p_lk.add_argument("--identity", default="meetmind-agent", help="bot participant identity")
    p_lk.add_argument("--no-tts", action="store_true", help="disable TTS output to room")

    p_rc = sub.add_parser("recall", help="send a Recall.ai bot to a meeting")
    p_rc.add_argument("meeting_url", help="meeting URL (Google Meet, Zoom, Teams)")
    p_rc.add_argument("--bot-name", default="MeetMind", help="display name for the bot")
    p_rc.add_argument("--no-tts", action="store_true", help="disable TTS output")
    p_rc.add_argument("--poll", action="store_true", help="poll for transcripts instead of webhooks (no ngrok needed)")

    p_vx = sub.add_parser("vexa", help="send a Vexa bot to a meeting")
    p_vx.add_argument("meeting_url", help="meeting URL (Google Meet, Zoom, Teams)")
    p_vx.add_argument("--bot-name", default="MeetMind", help="display name for the bot")
    p_vx.add_argument("--no-tts", action="store_true", help="disable TTS output")

    args = parser.parse_args()

    if args.cmd == "devices":
        from meetmind.audio.source import list_devices
        devs = list_devices()
        if not devs:
            print("No input devices found.")
            return 0
        print(f"{'ID':<4}  {'Name'}")
        print("-" * 40)
        for d in devs:
            print(f"{d['id']:<4}  {d['name']}")
        return 0

    if args.cmd == "replay":
        from cli.replay import run as replay_run
        return replay_run(args.path, session_id=args.session_id)

    if args.cmd == "live":
        from cli.live import run as live_run
        devices = [int(d) if d.isdigit() else d for d in args.devices] if args.devices else None
        return live_run(voice_path=args.voice, no_tts=args.no_tts, devices=devices)

    if args.cmd == "query":
        from cli.query import run as query_run
        return query_run(args.question, session_id=args.session_id)

    if args.cmd == "export":
        from cli.export import run as export_run
        return export_run(args.session_id, fmt=args.format)

    if args.cmd == "livekit":
        from cli.livekit import run as livekit_run
        return livekit_run(args.room, identity=args.identity, no_tts=args.no_tts)

    if args.cmd == "recall":
        from cli.recall import run as recall_run
        return recall_run(args.meeting_url, bot_name=args.bot_name, no_tts=args.no_tts, poll=args.poll)

    if args.cmd == "vexa":
        from cli.vexa import run as vexa_run
        return vexa_run(args.meeting_url, bot_name=args.bot_name, no_tts=args.no_tts)

    return 1


if __name__ == "__main__":
    sys.exit(main())
