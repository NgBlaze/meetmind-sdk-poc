# MeetMind POC

Local Python POC of the MeetMind core intelligence layer — Agent Core (③) + Knowledge Layer (④) — with a local audio connector and a FastAPI surface.

The agent listens to a meeting (live mic or file replay), decides whether to respond, generates RAG-augmented replies grounded in notes from past meetings, and captures decisions / action items / key points to a persistent knowledge store. No external meeting-platform integrations (Zoom RTMS / Google Meet Media API) — those are deliberately out of scope for the POC.

See [`implementation_plan.md`](implementation_plan.md) for the full design.

## Stack

- **LLM:** Groq API (Llama 3.1 8B Instant) — hosted, free tier
- **STT:** Faster-Whisper small (int8) — local, CPU
- **VAD:** WebRTC VAD — local, ~100KB C extension
- **Wake word:** OpenWakeWord (`hey_jarvis`) — local, ONNX runtime
- **TTS:** Piper TTS — local, CPU
- **Vector DB:** ChromaDB (persistent, file-backed) — gives MeetMind cross-session "team memory"
- **State:** SQLite
- **API:** FastAPI + CLI

---

## Setup

This project uses [uv](https://github.com/astral-sh/uv).

### 1. Clone and install

```bash
# core (Week 1 — text-only agent + RAG + API):
uv sync --extra dev

# audio (Week 2 — STT/VAD/wake/TTS):
uv sync --extra dev --extra audio
```

### 2. Configure environment

```bash
cp .env.example .env
# edit .env — set GROQ_API_KEY=gsk_... (only required var)
```

Get a free Groq key at <https://console.groq.com/keys>.
Every other env var has a sensible default — see `.env.example` for all 56 knobs across LLM, STT, VAD, wake, TTS, RAG, storage, API, and logging sections.

### 3. (Audio path only) Download wake-word ONNX models — one-time

```bash
uv run python -c "import openwakeword.utils; openwakeword.utils.download_models()"
```

### 4. (Audio path only) Download a Piper voice for TTS — optional

```bash
mkdir -p data/piper && cd data/piper
wget https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/low/en_US-lessac-low.onnx
wget https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/low/en_US-lessac-low.onnx.json
cd ../..
```

`cli live` auto-discovers `./data/piper/en_US-*-medium.onnx` or `-low.onnx`. Use `--voice <path>` to override or `--no-tts` to skip.

---

## Run — text-only demo (Week 1)

```bash
# 1. Run a transcript fixture through the agent.
uv run python -m cli replay fixtures/sprint_planning.json

# 2. Run the follow-up session — Carol asks "what did we decide about pricing
#    in the last sprint planning?", which exercises cross-session memory via
#    Chroma RAG (the answer is retrieved from session 1's persisted notes).
uv run python -m cli replay fixtures/followup_meeting.json

# 3. Post-session natural-language query (RAG over all stored notes).
uv run python -m cli query "what did we decide about pricing?"

# 4. Export captured notes (markdown or json).
uv run python -m cli export --session-id sprint_planning_2026_05_06 --format md
uv run python -m cli export --session-id sprint_planning_2026_05_06 --format json
```

---

## Run — audio demo (Week 2)

### A. Replay a recorded WAV

If you don't have a recording, synthesize one from a JSON fixture:

```bash
uv run python scripts/synthesize_fixture.py fixtures/sprint_planning.json \
  --voice data/piper/en_US-lessac-low.onnx \
  --out fixtures/sprint_planning.wav
```

Then run it through the full audio pipeline (Faster-Whisper STT → relevance → RAG responder → output):

```bash
uv run python -m cli replay fixtures/sprint_planning.wav
```

First run downloads the Faster-Whisper `small` model (~480MB). Subsequent runs are fast.

### B. Live mic

```bash
uv run python -m cli live              # with TTS (auto-discovers Piper voice)
uv run python -m cli live --no-tts     # text-only output
uv run python -m cli live --voice path/to/voice.onnx   # custom voice
```

Speak, pause, or say the wake word (`hey jarvis` by default — change via `WAKE_WORD` env). Ctrl+C to stop.

---

## Run — FastAPI

```bash
uv run uvicorn meetmind.api.app:create_app --factory --reload --port 8000
```

| Method | Path | Notes |
|---|---|---|
| GET  | `/healthz`                          | unauthenticated |
| POST | `/sessions`                         | start a session, returns session_id |
| POST | `/sessions/{id}/end`                | end and return SessionSummary |
| POST | `/ingest`                           | ingest a message, returns RelevanceDecision |
| POST | `/query`                            | RAG query across (or scoped to) a session |
| GET  | `/export/{id}?fmt=md\|json`          | export notes |

If `API_AUTH_TOKEN` is set in `.env`, all routes (except `/healthz`) require `Authorization: Bearer <token>`.

Example (text-only):

```bash
SID=$(curl -s -X POST :8000/sessions -H 'content-type: application/json' -d '{}' | jq -r .session_id)
curl -s -X POST :8000/ingest -H 'content-type: application/json' \
  -d "{\"session_id\":\"$SID\",\"text\":\"Hey MeetMind, what's our Q3 plan?\"}" | jq
curl -s -X POST :8000/query -H 'content-type: application/json' \
  -d '{"question":"what did we decide about pricing?"}' | jq
curl -s "localhost:8000/export/$SID?fmt=md"
```

---

## Tests

```bash
uv run pytest             # 13/13 passing
uv run pytest -v          # verbose
uv run pytest -k context  # by keyword
```

---

## Architecture

User code only sees `MeetMindSDK`. Everything else composes behind the facade:

```
MeetMindSDK
├── Orchestrator              (Agent Core)
│   ├── ContextListener       — rolling per-session deque
│   ├── RelevanceEngine       — reactive | passive | wake modes
│   ├── ControlledResponse    — RAG-augmented reply
│   └── NoteCapture           — decisions / actions / key_points
├── KnowledgeDB               — persistent ChromaDB (cross-session)
├── QueryEngine               — post-session NL query
├── StateRepository           — SQLite mirror
├── OutputDispatcher          — TextChannel + TTSChannel fan-out
└── LocalConnector            — MicSource | FileReplaySource → STT + VAD + wake
```

Subsystems are swappable behind the facade — replacing `LocalConnector` with `ZoomRTMSConnector` later is a clean change.

---

## Project layout

```
meetmind/                    # SDK package
├── sdk.py                       # MeetMindSDK facade
├── config.py                    # Settings (loads .env)
├── types.py                     # Pydantic types
├── core/                        # Agent Core: context, relevance, responder, orchestrator
├── knowledge/                   # store, note_capture, query_engine, exporter
├── llm/                         # GroqClient + prompts
├── audio/                       # connector, source, stt, vad, wake, tts
├── output/                      # dispatcher + channels
├── state/                       # SQLite db + repo + schema.sql
└── api/                         # FastAPI app

cli/                         # `python -m cli {replay|live|query|export}`
fixtures/                    # JSON transcript fixtures
scripts/                     # one-offs (synthesize_fixture.py, etc)
tests/                       # pytest suite
```

---

## Known limits

- **Whisper transcription artifacts on synthetic voices** — Piper-generated speech can confuse Whisper on numbers ($29 → "dollar 29"). Real recordings transcribe cleanly.
- **Groq free-tier rate limits (429s)** — the client auto-retries with exponential backoff; demos take longer but succeed.
- **No Silero VAD** — `silero-vad` pulls torch+torchaudio (~700MB); we use the lighter `webrtcvad-wheels` (~100KB) instead.
- **Wake word `hey_jarvis`** — pretrained model. Custom "hey meetmind" deferred per the plan.
