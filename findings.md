# MeetMind POC — Research Findings & Knowledge Transfer

**Prepared by:** Precious Okolaa  
**Date:** 2026-05-14

> This document covers two things: (1) the platform/technology research conducted during the POC, and (2) a full knowledge-transfer guide to the working codebase that was built from that research.

---

## Part A — What Was Built (Knowledge Transfer)

### A1. What MeetMind Is

MeetMind is a real-time AI meeting assistant. It listens to live meeting audio, decides whether to respond, generates RAG-augmented replies, and captures structured notes (decisions, action items, key points) into a persistent knowledge base. It exposes both a CLI and a FastAPI HTTP surface.

**Core loop:** Audio/transcript → STT → Context window → Relevance check (LLM) → Response (RAG + Groq LLM) → Notes capture → ChromaDB + SQLite persistence.

---

### A2. Repository Structure

```
meetmind-POC/
├── cli/                           CLI entry points
│   ├── __main__.py                Argument parser — registers all 8 commands
│   ├── live.py                    Live mic demo (local audio)
│   ├── replay.py                  Fixture replay from JSON or WAV files
│   ├── query.py                   Post-session Q&A via CLI
│   ├── export.py                  Export session notes as Markdown or JSON
│   ├── livekit.py                 Join a LiveKit room as MeetMind agent
│   ├── recall.py                  Deploy Recall.ai bot to Google Meet/Zoom/Teams
│   └── vexa.py                    Deploy Vexa bot to a meeting
│
├── meetmind/
│   ├── __init__.py                Public API exports (MeetMindSDK, Settings, types)
│   ├── sdk.py                     Main facade — wires all subsystems together
│   ├── config.py                  Settings dataclass; loads from env vars / .env
│   ├── types.py                   Pydantic models (Message, RelevanceDecision, Reply, Note…)
│   ├── logging_setup.py           Text/JSON log formatter setup
│   │
│   ├── core/
│   │   ├── orchestrator.py        Pipeline: ingest → context → relevance → response → notes
│   │   ├── context.py             Rolling deque-based window of recent messages per session
│   │   ├── relevance.py           LLM relevance gate (respond vs. stay silent)
│   │   └── responder.py           RAG-augmented reply generation (Chroma retrieval + Groq)
│   │
│   ├── knowledge/
│   │   ├── store.py               Thin ChromaDB wrapper for persistent note embeddings
│   │   ├── note_capture.py        LLM-driven extraction: decisions / action items / key points
│   │   ├── query_engine.py        Post-session NL Q&A with fallback to raw notes
│   │   └── exporter.py            Markdown and JSON export of session notes
│   │
│   ├── llm/
│   │   ├── client.py              Groq API wrapper with retry + JSON schema validation
│   │   └── prompts.py             All system/user prompt templates (relevance, responder, notes)
│   │
│   ├── audio/
│   │   ├── source.py              Audio sources: MicSource, MultiMicSource, FileReplaySource
│   │   ├── stt.py                 Faster-Whisper STT with sliding window buffering
│   │   ├── vad.py                 WebRTC VAD trigger (class named SileroVADTrigger — legacy name)
│   │   ├── wake.py                OpenWakeWord trigger with configurable cooldown
│   │   ├── tts.py                 Piper TTS local synthesis
│   │   ├── elevenlabs_tts.py      ElevenLabs cloud TTS alternative
│   │   ├── connector.py           LocalConnector: mic/WAV → STT → VAD/wake → SDK
│   │   ├── livekit_connector.py   LiveKit room connector (fully functional)
│   │   ├── recall_connector.py    Recall.ai bot connector (fully functional)
│   │   └── vexa_connector.py      Vexa bot connector (fully functional)
│   │
│   ├── output/
│   │   ├── dispatcher.py          Routes replies to one or more output channels
│   │   ├── text_channel.py        Prints replies to stdout
│   │   ├── tts_channel.py         Delegates to a local TTS instance
│   │   ├── livekit_tts_channel.py Publishes TTS audio into LiveKit room
│   │   ├── recall_tts_channel.py  Pushes TTS audio to Recall Output Media API
│   │   └── vexa_tts_channel.py    Calls Vexa Interactive Bots speak API
│   │
│   ├── state/
│   │   ├── db.py                  SQLite connection factory (WAL, busy timeout, schema init)
│   │   └── repo.py                Repository: sessions, messages, decisions, replies, notes index
│   │
│   └── api/
│       └── app.py                 FastAPI application (8 routes — see A5)
│
├── tests/
│   ├── test_llm_client.py         GroqClient unit tests
│   ├── test_scaffold.py           SDK init + session lifecycle
│   ├── test_context.py            ContextListener window behaviour
│   └── test_relevance.py          RelevanceEngine threshold + mode behaviour
│
├── data/                          Runtime data (SQLite + ChromaDB) — not committed in production
├── pyproject.toml                 Build + dependency config
├── platform_access_requirements.md  Steps to unblock Recall.ai / Google Meet / Zoom
└── findings.md                    This document
```

---

### A3. How the Pipeline Works

```
Audio/Transcript Input
        │
        ▼
  [Connector]  (LocalConnector / LiveKitConnector / RecallConnector / VexaConnector)
        │  raw transcribed text (Message)
        ▼
  [SDK.ingest()]
        │
        ├─► ContextListener.add()        rolling window of N recent messages
        │
        ├─► RelevanceEngine.decide()     LLM: should MeetMind respond now?
        │         │
        │         └── NO → store decision → done
        │
        ├─► Responder.generate()         RAG: retrieve similar notes → Groq LLM → Reply
        │
        ├─► NoteCapture.extract()        LLM: extract decisions/actions/key-points
        │
        ├─► KnowledgeStore.upsert()      embed + store in ChromaDB
        │
        └─► OutputDispatcher.send()      stdout / TTS / LiveKit / Recall / Vexa
```

**Persistence:** Sessions, messages, decisions, replies, and note indices go to SQLite (`data/meetmind.sqlite`). Note embeddings go to ChromaDB (`data/chroma/`).

---

### A4. Platform Connectors

All three meeting-platform connectors are **fully implemented** — none are stubs.

| Connector | File | Trigger mechanism | TTS back-channel | Status |
|-----------|------|-------------------|-----------------|--------|
| Local | `audio/connector.py` | Mic or WAV replay | Piper / ElevenLabs via speakers | Working |
| LiveKit | `audio/livekit_connector.py` | Participant audio tracks | LiveKit AudioSource publish | Working — needs LiveKit server + token |
| Recall.ai | `audio/recall_connector.py` | Webhook or polling | Recall Output Media API | Working — **needs Recall API key** |
| Vexa | `audio/vexa_connector.py` | WebSocket transcripts | Vexa Interactive Bots speak API | Working — Vexa cloud broken for Google Meet |

See [`platform_access_requirements.md`](platform_access_requirements.md) for exact steps to unblock each platform.

---

### A5. FastAPI Routes

Start: `uv run uvicorn meetmind.api.app:create_app --factory --port 8000`

| Method | Route | Auth | Description |
|--------|-------|------|-------------|
| GET | `/healthz` | no | Health check |
| GET | `/sessions` | yes* | List all stored sessions |
| POST | `/sessions` | yes* | Start a new session |
| POST | `/sessions/{session_id}/end` | yes* | End session → returns `SessionSummary` |
| POST | `/process_message` | yes* | Full pipeline: ingest + context + relevance + response + notes |
| POST | `/should_respond` | yes* | Relevance check only — no state written |
| GET | `/get_summary/{session_id}` | yes* | Export notes (`?fmt=md` or `?fmt=json`) |
| POST | `/query` | yes* | Post-session NL Q&A; accepts `session_id` or `meeting_title` |

*Set `API_AUTH_TOKEN` env var to enable Bearer token auth; omit to run open.

---

### A6. CLI Commands

Entry point: `uv run meetmind <command>` or `python -m cli <command>`

| Command | Key args | What it does |
|---------|----------|--------------|
| `devices` | — | List audio input devices + indices |
| `live` | `--voice`, `--no-tts`, `--devices` | Capture from mic(s) with live TTS |
| `replay` | `<path>` (JSON or WAV), `--session-id` | Replay fixture through full pipeline |
| `query` | `<question>`, `--session-id` | Post-session Q&A |
| `export` | `--session-id` (required), `--format md\|json` | Export session notes |
| `livekit` | `<room>`, `--identity`, `--no-tts` | Join LiveKit room as MeetMind agent |
| `recall` | `<meeting_url>`, `--bot-name`, `--no-tts`, `--poll` | Deploy Recall.ai bot |
| `vexa` | `<meeting_url>`, `--bot-name`, `--no-tts` | Deploy Vexa bot |

---

### A7. Key Configuration (`.env`)

| Variable | Default | Description |
|----------|---------|-------------|
| `GROQ_API_KEY` | — | **Required.** Groq LLM API key |
| `MEETMIND_DEMO_MODE` | `false` | Bypass relevance gate; always respond |
| `MEETMIND_RELEVANCE_THRESHOLD` | `0.6` | 0–1; higher = more selective |
| `MEETMIND_CONTEXT_WINDOW` | `10` | Recent messages kept in context |
| `MEETMIND_DB_PATH` | `data/meetmind.sqlite` | SQLite file |
| `MEETMIND_CHROMA_PATH` | `data/chroma` | ChromaDB directory |
| `API_AUTH_TOKEN` | — | Bearer token for FastAPI (unset = open) |
| `API_CORS_ORIGINS` | `*` | Comma-separated CORS origins |
| `RECALL_API_KEY` | — | Recall.ai API key |
| `RECALL_WEBHOOK_URL` | — | Public URL for Recall webhook (ngrok auto-tunnels if unset) |
| `LIVEKIT_URL` | — | LiveKit server WebSocket URL |
| `LIVEKIT_API_KEY` | — | LiveKit API key |
| `LIVEKIT_API_SECRET` | — | LiveKit API secret |
| `VEXA_API_KEY` | — | Vexa API key |
| `ELEVENLABS_API_KEY` | — | ElevenLabs TTS key (alternative to Piper) |

---

### A8. Dependencies

**Core (always installed):** `pydantic`, `python-dotenv`, `groq`, `chromadb`, `fastapi`, `uvicorn`

**Optional extras (install with `uv sync --extra <name>`):**

| Extra | Packages | Purpose |
|-------|---------|---------|
| `audio` | faster-whisper, sounddevice, soundfile, openwakeword, piper-tts, numpy, webrtcvad-wheels | Local mic + STT + wake word + TTS |
| `livekit` | livekit, livekit-agents, livekit-plugins-silero | LiveKit room connector |
| `recall` | aiohttp, pydub | Recall.ai connector |
| `vexa` | aiohttp | Vexa connector |
| `rag-extras` | sentence-transformers | Alternative MiniLM embedder (Chroma ONNX used otherwise) |
| `dev` | pytest, pytest-asyncio | Test suite |

---

### A9. What Was Cleaned Up (May 2026)

**Removed: stale log file** (`# empty → stderr only`, 628 KB)  
A captured test-run log sitting as an untracked file at the repo root. No place in version control; deleted.

**Removed: dead llama-index dependencies**  
The `rag-extras` optional group previously listed four llama-index packages (`llama-index-core`, `llama-index-vector-stores-chroma`, `llama-index-embeddings-huggingface`, `llama-index-llms-groq`) that were never imported anywhere in the codebase. These were leftovers from an earlier RAG design that was not implemented — the project uses ChromaDB directly. Removed from `pyproject.toml`. `sentence-transformers` was kept because `knowledge/store.py` has a conditional embedder path that uses it when installed.

---

### A10. What Still Needs to Be Done to Ship

| Gap | Effort | Notes |
|-----|--------|-------|
| **Recall.ai API key** | ~1 day | Fastest path to live meetings. Business email required for signup. Code is ready. |
| **Google Meet (native)** | 3–5 days | Developer Preview — needs Workspace account, GCP project, OAuth, C++ ref client. |
| **Zoom RTMS** | 1–2 weeks | GA but must contact Zoom sales to enable. Python SDK available. |
| **`uv sync` after dep removal** | Minutes | Re-generate lock file after removing llama-index deps. |
| **`.env` file** | Minutes | Create from the table in A7 before running any command. |

---

### A11. Running the Project

```bash
# Install core deps
uv sync

# Install with audio + a connector
uv sync --extra audio --extra recall

# Create .env (see A7 for all variables)
echo "GROQ_API_KEY=your_key_here" > .env

# Run a local demo (replay a test fixture)
uv run meetmind replay tests/fixtures/sprint_planning.json

# Start the FastAPI server
uv run uvicorn meetmind.api.app:create_app --factory --port 8000

# Run tests
uv run pytest
```

---

### A12. Key Design Decisions

- **Lazy imports for optional deps.** Audio, connector, and LLM packages are only imported at first use, so the core SDK loads without any extras installed.
- **Relevance gate before response.** Every message passes an LLM relevance check before the assistant replies. Tunable via `MEETMIND_RELEVANCE_THRESHOLD` or bypassed with `MEETMIND_DEMO_MODE=true`.
- **ChromaDB directly, not LlamaIndex.** Direct ChromaDB queries are used for retrieval — lighter, no framework abstraction at POC scale. LlamaIndex was considered but not implemented (see §17 below for the research).
- **SQLite for session state.** WAL mode + busy timeout makes it safe for concurrent reads from the API while connectors write. No external database required.
- **Connectors share one interface.** `run(sdk, session_id)` → async `_arun()` loop. Swapping platforms requires only changing the connector in the CLI.

---

## Part B — Platform & Technology Research

### B1. Google Meet Developer Ecosystem

Google Meet provides three integration points for developers:

| Integration | Purpose | Status |
|---|---|---|
| Meet Add-ons SDK for Web | Embed apps inside Meet (side panel + main stage) | GA |
| Meet REST API | Create/manage meetings, retrieve conference data | GA |
| Meet Media API | Access real-time audio/video streams during a meeting | Developer Preview |

---

## 1. Google Meet REST API

A standard REST API for meeting lifecycle management.

### Capabilities
- Create meeting spaces
- Get meeting space/conference by resource name
- List participants and participant sessions
- Fetch artifacts (recordings, transcripts, transcript entries)
- Subscribe to Meet events via Google Workspace Events API

### Use Cases
- **Before a conference:** Create spaces, manage invitees, pre-configure settings
- **During a conference:** Retrieve metadata to adapt app behavior
- **After a conference:** Fetch recordings/transcriptions, run through AI models

### Key Terms
- **Meeting space** — persistent virtual room (one active conference at a time)
- **Conference** — instance of a call within a meeting space
- **Conference record** — unique ID per conference instance (`conferenceRecords/{id}`)
- **Meeting code** — 10-char typeable string (e.g., `abc-mnop-xyz`), expires ~365 days after last use
- **Participant session** — unique per participant-device pair per call
- **Artifacts** — recordings/transcripts saved to organizer's Google Drive

### Authentication
- OAuth 2.0 required
- Supports service accounts with domain-wide delegation

---

## 2. Google Meet Media API (Developer Preview)

Provides real-time access to audio, video, and participant metadata from live conferences via WebRTC.

### Capabilities
- Consume video streams (feed to AI models, custom recordings)
- Consume audio streams (transcription, captions, AI chatbot, denoising)
- Consume participant metadata (presence detection, analytics)

### Architecture
- WebRTC-based connection to Meet's SFU (Selective Forwarding Unit)
- **Virtual Media Streams** — aggregated streams from SFU (capped number per client)
- **CSRC** (Contributing Source) — identifies true source participant in each RTP packet
- **Data Channels** — for requesting resources (dedicated channel per resource type, replaces HTTP)
- **ICE** for connectivity establishment
- SDP offer/answer negotiation (client always creates the offer)
- Reference client available in **C++**

### Lifecycle
1. Bot attempts to join via third-party website
2. Connection rejected if: underage accounts present, encrypted/watermarked meeting, admin disallows, Calendar host hasn't granted permission
3. For consumer (@gmail.com) meetings, the initiator must be present
4. Once connected, host/co-host/same-org participants see initiation dialog
5. Anyone can stop the Media API connection during a call

### Consent Requirements
- **Google Workspace meetings:** Consenter must be in the org that owns the meeting
- **Consumer meetings (@gmail.com):** The initiator must be present to consent

### Constraints
- Cannot connect to encrypted meetings or meetings with watermarks
- All participants must be enrolled in Developer Preview for testing
- Cap on number of virtual audio/video streams per client
- If real-time access isn't needed, Google recommends using REST API for recordings/transcripts instead

---

## 3. Meet Add-ons SDK for Web

Lets you embed your app as an add-on inside Google Meet.

### Key Concepts
- **Side panel** — vertical panel on the right; entry point for add-on
- **Main stage** — central area for larger content; rendered by its own HTML page calling `createAddonSession`
- Published on **Google Workspace Marketplace**
- Supports **Co-Doing API** (real-time collaboration) and **Co-Watching API** (synchronized viewing)

### Not needed for MeetMind unless we want to embed UI directly inside Meet.

---

## 4. Developer Preview Program

### What It Is
The Google Workspace Developer Preview Program gives developers early access to unreleased features (including the Meet Media API). It is **free** — there is no cost to join.

### How to Join

1. **Read the Program Terms** — features in Developer Preview may NOT be included in public applications prior to GA announcement
2. **Fill in the application form:**
   https://docs.google.com/forms/d/e/1FAIpQLSd7BiMXXHDlUDkF7G0TSY5zfJbQwFNH3m6K_ZYFi3vCHLFbng/viewform?resourcekey=0-1uHeVg8junj3PPTLNcn7WQ
3. **Provide:**
   - Google Workspace account (cannot be a service account)
   - Google Cloud project number
4. **Wait for verification** — Google verifies your Workspace account, adds you to a Google Group, and registers your GCP project. Takes ~a couple of days.
5. **Receive confirmation email** — you're now enrolled

### Requirements
- A **Google Workspace account** (Business, Enterprise, Education all accepted; plain @gmail.com may not qualify)
- A **Google Cloud project** with a project number
- Your email must accept being added to Google Groups
- Cannot register service accounts (use domain-wide delegation instead)

### Key Restrictions
- Features **cannot be shared publicly** before GA announcement
- You cannot grant end users outside your domain access to apps built on pre-GA APIs unless Google specifically grants permission
- Pre-GA APIs are provided "AS IS" with no warranties
- Google may use data submitted via pre-GA APIs to improve those APIs

### For the Meet Media API Specifically
- Your GCP project must be enrolled
- Your OAuth principal must be enrolled
- **All participants in the conference** must be enrolled (critical constraint for testing)

### Support
- Feedback via Google Issue Tracker (use dedicated templates)
- Add/remove emails: https://docs.google.com/forms/d/e/1FAIpQLScXoXMKj6pzgLNXzwuA2n4kWfFXgebXO8pJy6aZzH9C4hmw5w/viewform
- Add/remove GCP projects: https://docs.google.com/forms/d/e/1FAIpQLSebRuwRJzPYpIGAg2HcEhX7uVDjbCvABb2hNsrrTWj9PaPPKw/viewform
- Email: workspace-dpp-mod@google.com

---

---

## Zoom Developer Ecosystem

Zoom provides several developer integration points:

| Integration | Purpose | Status |
|---|---|---|
| Zoom REST API | Create/manage meetings, users, recordings | GA |
| Zoom Meeting SDK | Embed Zoom meeting UI in your app (Web, iOS, Android, macOS, Windows, Linux, Electron) | GA |
| Zoom Apps | Third-party apps embedded inside the Zoom client | GA |
| **Realtime Media Streams (RTMS)** | Access live audio, video, screen share, and transcript data from meetings | **GA — Available to all developers** |
| Zoom AI Services (Scribe API) | Speech-to-text transcription for audio files | GA |
| AI Companion API | Manage AI Companion interactions, archive conversations | GA |

---

## 5. Zoom Realtime Media Streams (RTMS)

**This is Zoom's equivalent of Google Meet Media API — but it's already GA (Generally Available).**

### What It Is
A data pipeline that gives your app access to **live audio, video, and transcript data** from Zoom meetings — without needing a bot/participant in the meeting.

### Key Advantages Over Google Meet Media API
- **Already GA** — no Developer Preview restrictions
- **No requirement for all participants to be enrolled** in anything
- **No bot joins the meeting** — RTMS is a server-side data pipeline
- **SDKs available in Node.js and Python** (not just C++)
- **Diarized transcripts built-in** — identifies who said what and when

### Features
- Separated audio for individual and merged tracks
- HD video data (up to 30 FPS)
- Screen share data
- Signaling events, timestamps, and meeting metadata
- Participant join/leave events
- **Diarized transcripts** (what was said, who said it, when)

### How Streams Launch
- **Automatically** — when a user joins or hosts a meeting
- **On-demand** — via REST API calls with meeting/webinar ID
- **From a Zoom App** — using the `startRTMS()` method

### In-Meeting User Experience
1. Participant brings an RTMS-enabled app to a meeting
2. A request is sent to the host to access content
3. Host reviews and Approves or Denies
4. Once approved, Zoom client displays disclosure to everyone
5. Everyone can click "View apps" to see which apps are accessing content
6. **Active App Notifier (AAN)** shows app status to all participants
7. Host can set permissions for all RTMS apps; participants can pause/stop their own app

### Getting Started
1. **Contact Zoom** to enable RTMS on your account — fill out: https://www.zoom.com/en/realtime-media-streams/#form
2. Add RTMS scopes to your app
3. Start developing using:
   - RTMS SDK (Node.js / Python): https://github.com/zoom/rtms
   - WebSockets for transcripts
   - REST API for on-demand streams

### Requirements
- Zoom account with RTMS enabled (must contact Zoom sales/account team)
- OAuth 2.0 or Server-to-Server OAuth app
- RTMS scopes added to your app

### Pricing
- Must contact Zoom account team — **likely requires a paid Zoom plan** (Business/Enterprise tier) and possibly additional RTMS licensing
- Not a self-serve feature; requires Zoom to enable it on your account

---

## 6. Zoom REST API (Meetings)

### Capabilities
- Create/schedule/update/delete meetings
- List meetings for a user
- Get meeting details, participants, recordings
- Webhooks for real-time event notifications (meeting.started, meeting.ended, participant.joined, etc.)
- WebSockets (public beta) for event notifications

### Authentication
- OAuth 2.0 (user-level)
- Server-to-Server OAuth (app-level, no user interaction)
- Base URL: `https://api.zoom.us/v2/`

---

## 7. Zoom Meeting SDK

### What It Is
Embed the full Zoom meeting experience in your own app or website.

### Platforms
Android, iOS, macOS, Windows, Web, Electron, Linux, Unreal, React Native

### Key Feature for MeetMind
- **Access to raw data** — direct access to raw video and audio on native platforms
- Useful for: custom live transcription, video analysis, audio analysis
- Requires Meeting SDK (native platforms only for raw data)

### Authorization
- SDK JWT tokens
- ZAK (Zoom Access Key) tokens
- OBF (On Behalf Of) tokens

---

## 8. Zoom AI Services

### Scribe API
- Speech-to-text transcription
- Batch processing (up to 1,000 audio files per job)
- Smart formatting (timestamps, punctuation, speaker separation)
- Supports WAV, M4A, MP3, MP4
- Currently English only

---

## Comparison: Google Meet vs Zoom for MeetMind

| Criteria | Google Meet Media API | Zoom RTMS |
|---|---|---|
| **Status** | Developer Preview | **GA (Generally Available)** |
| **Real-time audio** | Yes (WebRTC) | Yes (data pipeline) |
| **Real-time video** | Yes (WebRTC) | Yes (HD, 30 FPS) |
| **Real-time transcripts** | No (must build own) | **Yes (diarized, built-in)** |
| **Bot joins meeting?** | Yes (visible to participants) | **No (server-side pipeline)** |
| **Participant restrictions** | All must be enrolled in Dev Preview | **None** |
| **SDK languages** | C++ reference client | **Node.js, Python** |
| **Can ship publicly?** | Not until GA | **Yes, now** |
| **How to enable** | Apply to Developer Preview (free, ~2 days) | Contact Zoom account team |
| **Pricing** | Free (during preview) | Likely requires paid Zoom plan + RTMS enablement |
| **Consent model** | Calendar setting + in-meeting dialog | Host approves in-meeting |
| **Screen share access** | Not mentioned | **Yes** |
| **Speaker identification** | Via CSRC in RTP packets | **Built-in diarization** |

---

## Key Takeaway for MeetMind POC

### Google Meet
- Developer Preview Program is **free** to join
- Main barrier: all meeting participants must be enrolled during testing
- Acceptable for POC (controlled test environment)
- Risk: may never reach GA

### Zoom
- RTMS is **already GA** and production-ready
- Main barrier: must contact Zoom sales to enable (likely paid)
- **Much better developer experience** — Node.js/Python SDKs, built-in transcripts, no bot needed
- Can ship publicly immediately

---

## RTMS Data Flow & Limitations

### What You Get in Real-Time (No Bot Needed)
- **Real-time audio** — streamed to your app as it happens (individual + merged tracks)
- **Real-time video** — HD, up to 30 FPS
- **Real-time transcripts** — diarized (who said what, when), as speech occurs
- **Participant events** — who joined, who left, timestamps
- **Screen share data** — live

All data is **instantaneous** — same latency as any real-time stream. Data flows **during** the meeting, not after.

### What RTMS Cannot Do (One-Way Pipeline)
- ❌ Speak into the meeting (no audio output back into the call)
- ❌ Show video in the meeting
- ❌ Send messages into meeting chat directly via RTMS

RTMS is a **receive-only pipeline** — you listen but cannot talk back through RTMS itself.

### How to Surface Insights Back to Participants

Combine RTMS with other Zoom APIs to push results back:

1. **RTMS** — receives live audio/video/transcripts
2. **Zoom Apps SDK** — embed a panel in the Zoom client showing live action items, suggestions, insights
3. **Zoom Chat API / Webhooks** — send messages or notifications to participants

### MeetMind Architecture Pattern

```
[Meeting Audio/Video] → RTMS → [Your Server] → AI Processing → [Zoom App Panel / Chat / Dashboard]
                                                                   (live action items, summaries, insights)
```

Participants see a live sidebar with AI-generated insights — not a bot talking. This is a better UX than a bot participant.

---

## Bot-in-Meeting (Google Meet) vs Server-Side Pipeline (Zoom RTMS)

### Google Meet Media API — Bot Joins as a Participant
- A WebRTC client **physically joins** the meeting as a visible participant
- Shows up in the participant list (e.g., "MeetMind Bot")
- Participants see it join, may feel surveilled
- Takes a participant slot
- Host must admit it / grant consent via Calendar or in-meeting dialog
- If host kicks it, you lose the stream
- Must manage bot infrastructure (always-on WebRTC client in C++)

### Zoom RTMS — Server-Side Pipeline (No Bot)
- **No entity joins the meeting** — data flows from Zoom's servers directly to your app
- Participants are still notified (Active App Notifier — transparency preserved)
- No extra "person" in the call
- No participant slot consumed
- Host approves once, then it runs silently
- More scalable — no per-meeting bot instances to manage
- App just receives data via SDK/WebSocket

### Why This Matters for MeetMind
1. **UX** — A bot in a meeting is distracting and signals "you're being watched." A background pipeline feels native and professional.
2. **Scalability** — Running a persistent WebRTC C++ client per meeting is expensive infrastructure. RTMS just pushes data to your endpoint.
3. **Reliability** — Bot can be kicked, disconnected, or fail. RTMS is Zoom infrastructure handling media routing.
4. **Trust** — Users are more likely to adopt a tool that doesn't add a visible participant to their call.

---

### Recommendation
**For fastest path to a working POC: Zoom RTMS** — it's GA, has Node.js/Python SDKs, built-in diarized transcripts, and no participant enrollment restrictions. Contact Zoom to enable RTMS on your account.

**For Google Meet support: apply to Developer Preview** (already done) and build in parallel, knowing it's a longer-term bet.

---

## 9. Open-Source Speech-to-Text (STT) Options

### A. OpenAI Whisper
- **Repo:** https://github.com/openai/whisper (99k stars)
- **License:** MIT
- **Languages:** Multilingual (100+ languages)
- **Models:** tiny (39M) → base (74M) → small (244M) → medium (769M) → large (1550M) → turbo (809M)
- **How it works:** Transformer seq2seq model; processes audio in 30-second sliding windows
- **Strengths:** Best accuracy across languages, handles accents well, translation built-in
- **Weaknesses:** Not designed for real-time streaming out of the box; batch-processes full audio files
- **Install:** `pip install openai-whisper` + ffmpeg
- **Use case for MeetMind:** High-accuracy transcription if you can tolerate slight latency; good fallback if Zoom's built-in diarized transcripts aren't sufficient

### B. Faster-Whisper (CTranslate2)
- **Repo:** https://github.com/SYSTRAN/faster-whisper (22.7k stars)
- **License:** MIT
- **What it is:** Reimplementation of Whisper using CTranslate2 inference engine
- **Speed:** Up to **4x faster** than original Whisper, less memory usage
- **Features:**
  - INT8 quantization (CPU + GPU)
  - Batched transcription (batch_size=8 → 16s for 13min audio on GPU)
  - Word-level timestamps
  - Silero VAD (Voice Activity Detection) built-in
  - Distil-Whisper compatible
- **Benchmarks (13 min audio, NVIDIA RTX 3070 Ti):**
  - Original Whisper large-v2: 2m23s, 4708MB
  - Faster-Whisper large-v2 (fp16): 1m03s, 4525MB
  - Faster-Whisper large-v2 (batch, int8): **16s**, 4500MB
- **Real-time streaming:** Community integrations exist:
  - **WhisperLive** — nearly-live transcription using faster-whisper backend
  - **Whisper-Streaming** — real-time streaming with adaptive latency (state of the art)
  - **speaches** — OpenAI-compatible server with streaming + live transcription
- **Use case for MeetMind:** **Primary recommendation for STT** — fast enough for near-real-time, excellent accuracy, Python native

### C. Vosk
- **Repo:** https://github.com/alphacep/vosk-api (14.7k stars)
- **License:** Apache 2.0
- **What it is:** Offline speech recognition toolkit
- **Languages:** 20+ (English, German, French, Spanish, Chinese, Russian, etc.)
- **Key features:**
  - Very small models (50MB)
  - Zero-latency streaming API (true real-time)
  - Speaker identification
  - Reconfigurable vocabulary
  - Runs on Raspberry Pi to big clusters
- **Bindings:** Python, Java, Node.JS, C#, C++, Rust, Go, Kotlin, Ruby
- **Strengths:** Truly real-time, lightweight, works offline, great for edge/embedded
- **Weaknesses:** Lower accuracy than Whisper, fewer languages, older architecture
- **Use case for MeetMind:** Good if you need ultra-low latency and minimal resources; otherwise Faster-Whisper is better for accuracy

### D. WhisperX (Speaker Diarization + Whisper)
- **Repo:** https://github.com/m-bain/whisperX
- **License:** BSD
- **What it is:** Whisper + forced word alignment (wav2vec2) + speaker diarization
- **Key features:**
  - Accurate word-level timestamps via wav2vec2 alignment
  - Speaker diarization (who said what)
  - Uses faster-whisper as backend
- **Use case for MeetMind:** If Zoom RTMS transcripts aren't available or you need custom diarization for Google Meet path

---

## 10. Open-Source Text-to-Speech (TTS) Options

### A. Coqui TTS (🐸TTS)
- **Repo:** https://github.com/coqui-ai/TTS (45.2k stars)
- **License:** MPL-2.0
- **What it is:** Deep learning toolkit for text-to-speech generation
- **Languages:** 1100+ (via Fairseq models)
- **Key models:**
  - **XTTS v2** — multilingual (16 languages), voice cloning, <200ms streaming latency
  - VITS, YourTTS, Bark, Tortoise
- **Features:**
  - Multi-speaker, multi-lingual
  - Voice cloning from short audio sample
  - Voice conversion
  - Streaming with <200ms latency (XTTS)
  - Docker image available
- **Install:** `pip install TTS`
- **Status:** Company shut down but library is maintained open-source; last release Dec 2023
- **Use case for MeetMind:** If the agent needs to speak back to users (e.g., voice summaries, audio notifications)

### B. Piper TTS
- **Repo:** https://github.com/rhasspy/piper (10.9k stars) → moved to https://github.com/OHF-Voice/piper1-gpl
- **License:** MIT (original) / GPL (new)
- **What it is:** Fast, local neural TTS system
- **Strengths:** Very fast inference, low resource, great for embedded/edge
- **Weaknesses:** Fewer voices, less natural than XTTS
- **Use case for MeetMind:** If you need ultra-lightweight TTS for quick responses

### C. Edge-TTS (Microsoft)
- **Not open-source but free:** Uses Microsoft Azure's edge TTS API
- **Extremely natural voices**
- **No API key needed** (uses same endpoint as Edge browser's read-aloud)
- **Install:** `pip install edge-tts`
- **Use case for MeetMind:** Quick MVP with natural voices, no cost, but depends on Microsoft's service

---

## 11. STT/TTS Recommendation for MeetMind

### For Speech-to-Text (listening to meetings):

| Priority | Tool | Why |
|---|---|---|
| **1st choice** | Zoom RTMS built-in transcripts | Already diarized, zero processing cost, real-time |
| **2nd choice (self-hosted)** | Faster-Whisper + WhisperLive | Near-real-time, highest accuracy, Python native |
| **3rd choice (low resource)** | Vosk | True real-time streaming, tiny models, works offline |

### For Text-to-Speech (agent speaking/reading back):

| Priority | Tool | Why |
|---|---|---|
| **1st choice (quality)** | Coqui XTTS v2 | Multilingual, voice cloning, <200ms streaming, open source |
| **2nd choice (speed)** | Piper | Ultra-fast, minimal resources |
| **3rd choice (MVP)** | Edge-TTS | Natural voices, free, zero setup |

### Key Insight
If using Zoom RTMS, you likely **don't need your own STT** for the primary transcription — RTMS provides diarized transcripts already. You'd only need Faster-Whisper as a fallback for the Google Meet path (where you receive raw audio via Media API and must transcribe it yourself).

---

## 12. Silence Detection → AI-Initiated Conversation

### Concept
When the system detects silence/quietness in a meeting, it uses the context it has gathered (transcript, topics, action items) to let AI start meaningful conversations — asking relevant questions, suggesting next topics, or offering insights.

### Architecture

```
1. RTMS/Media API → audio stream
2. Silero VAD monitors audio energy levels
3. When silence > threshold (e.g., 5 seconds):
   a. Collect last N minutes of transcript context
   b. Send to LLM: "Given this meeting discussion about X, suggest a meaningful
      question or insight to move the conversation forward"
   c. LLM responds
   d. Push response to Zoom App panel OR TTS → speaker
4. Reset silence timer when speech resumes
```

### Components Needed

| Component | Tool | Open Source? |
|---|---|---|
| **Silence/VAD detection** | Silero VAD (built into Faster-Whisper), or WebRTC VAD | Yes, free |
| **Context accumulation** | Your app (stores running transcript, topics, action items) | You build this |
| **AI response generation** | Open-source LLM (see below) | Yes |
| **Output to meeting** | TTS (Coqui XTTS) or Zoom App panel text | Yes |

### Silero VAD (Silence Detector)

```python
# Already included with faster-whisper, or standalone:
# pip install silero-vad
import torch
model, utils = torch.hub.load('snakers4/silero-vad', 'silero_vad')
(get_speech_timestamps, _, read_audio, *_) = utils

# Returns timestamps of speech segments — gaps between them = silence
speech_timestamps = get_speech_timestamps(audio, model)
```

No separate tool needed — Silero VAD is lightweight, open source, and already bundled with Faster-Whisper.

---

## 13. Open-Source LLMs for MeetMind

### Model Comparison

| Model | Provider | Parameters | Context Window | Strengths | License |
|---|---|---|---|---|---|
| **Llama 3.1** | Meta | 8B / 70B / 405B | 128K tokens | Best overall open-source, long context | Llama 3.1 Community |
| **Mistral / Mixtral** | Mistral AI | 7B / 8x7B MoE | 32K tokens | Fast, efficient MoE architecture | Apache 2.0 |
| **Phi-3 / Phi-4** | Microsoft | 3.8B / 14B | 128K tokens | Extremely good for size, fast inference | MIT |
| **Gemma 2** | Google | 2B / 9B / 27B | 8K tokens | Good reasoning, small footprint | Gemma Terms |
| **Qwen 2.5** | Alibaba | 7B / 14B / 72B | 128K tokens | Strong multilingual, coding, reasoning | Apache 2.0 |

### Recommendation for MeetMind

**Primary: Llama 3.1 8B or Mistral 7B**
- Small enough for fast inference (~100-200ms on GPU)
- Smart enough to generate contextual meeting suggestions
- Long context window (128K) means you can feed entire meeting transcripts

**For resource-constrained environments: Phi-3 3.8B**
- Runs well on consumer hardware
- Surprisingly capable for its size

### Serving Options

| Tool | What It Does | Best For |
|---|---|---|
| **Ollama** | Easy local LLM runner (`ollama run llama3.1`) | Quick dev/prototyping |
| **vLLM** | High-throughput API server with batching | Production serving |
| **llama.cpp** | CPU-friendly inference (GGUF format) | Machines without GPU |
| **TGI** (HuggingFace) | Text Generation Inference server | Production with HF ecosystem |

### Meeting-Specific LLM Capabilities Needed

1. **Summarization** — condense transcript into key points
2. **Action item extraction** — identify tasks and owners
3. **Question generation** — "What about the timeline for X?" during silence
4. **Topic detection** — track what's being discussed
5. **Sentiment analysis** — detect if discussion is stuck or heated

All of these work well with Llama 3.1 8B / Mistral 7B without fine-tuning — just prompt engineering.

---

## 14. Wake Word Detection (Trigger AI Speaking)

### Concept
Instead of only relying on silence detection, users can explicitly trigger the AI using wake words (like Siri/Alexa). This gives users direct control over when the AI speaks.

### Open-Source Wake Word Engines

| Tool | Stars | License | How It Works |
|---|---|---|---|
| **OpenWakeWord** | 1k+ | Apache 2.0 | Train custom wake words easily, runs on CPU, fully open source |
| **Porcupine** (Picovoice) | 3.5k | Free tier (limited) | Custom wake words, on-device, very accurate |
| **Snowboy** | 3k | Apache 2.0 | Archived but still works; custom hotwords |
| **Mycroft Precise** | 600+ | Apache 2.0 | Lightweight, trainable, designed for voice assistants |
| **Vosk** (keyword spotting) | 14.7k | Apache 2.0 | Built-in keyword/phrase spotting mode |

### Recommendation: OpenWakeWord
Fully open source (Apache 2.0), easy to train custom wake words like:
- "Hey MeetMind"
- "MeetMind, what do you think?"
- "Summarize this"
- "Action items"

```python
# pip install openwakeword
from openwakeword.model import Model

model = Model(wakeword_models=["hey_meetmind.onnx"])

# Feed audio chunks continuously
prediction = model.predict(audio_chunk)
if prediction["hey_meetmind"] > 0.5:
    # Wake word detected! Trigger AI response
    trigger_ai_response(context=current_transcript)
```

### Combined Trigger Architecture

```
[Audio Stream] ──┬── VAD (Silero) ──→ Silence > 5s? ──→ AI suggests (passive)
                 │
                 └── Wake Word (OpenWakeWord) ──→ "Hey MeetMind" detected ──→ AI responds (active)
```

### Two Trigger Modes
1. **Passive (silence-based):** AI offers suggestions when nobody's talking (can be turned off)
2. **Active (wake word):** User explicitly asks the AI to speak — always responds

This gives users the Siri/Alexa experience inside a meeting, with full user control over when the AI participates.

---

## 15. Testing POC Without Live Meeting Access

### Approach
The core AI pipeline is **100% independent** of the meeting platform. Build and test it locally using simulated audio — no Zoom RTMS or Google Meet Developer Preview needed.

### How to Simulate Meeting Audio

1. **Recorded meeting audio files** — download any sample meeting recording (YouTube, past meetings) and feed through the pipeline as if it were a live stream
2. **Microphone input** — capture mic in real-time, process through STT → LLM → TTS chain; simulate multiple speakers with friends or multi-speaker audio clips
3. **Mock RTMS server** — stream audio chunks from a file at real-time speed; app processes it identically to real RTMS

### What Can Be Fully Tested Now (No Blockers)

| Feature | How to Test |
|---|---|
| **Real-time transcription** | Feed audio file/mic into Faster-Whisper |
| **Speaker diarization** | WhisperX on recorded multi-speaker audio |
| **Silence detection (VAD)** | Silero VAD on any audio stream |
| **Wake word detection** | Speak "Hey MeetMind" into mic → OpenWakeWord |
| **LLM context processing** | Feed transcript text → Llama 3.1 → get suggestions |
| **TTS output** | LLM response → Coqui XTTS → hear it speak |
| **End-to-end pipeline** | Mic → STT → VAD/Wake → LLM → TTS → speaker |

### What Requires Meeting Platform Access (Later)
- Receiving streams from a real Zoom/Meet meeting
- Pushing output back to a Zoom App panel
- That's just the **connector layer** — the intelligence is all testable now

### Phased Test Plan

```
Phase 1 (NOW — no blockers):
  Record/mic audio → Faster-Whisper → transcript → Silero VAD + OpenWakeWord → LLM → TTS

Phase 2 (After Zoom/Meet access granted):
  Swap "Record/mic audio" with Zoom RTMS stream
  Swap "TTS output" with Zoom App panel + TTS into meeting
```

---

## 16. Building as an SDK

### Why Build as an SDK
1. **Platform-agnostic** — same core intelligence works with Zoom, Google Meet, Teams, or any future platform
2. **Reusable** — other developers can integrate MeetMind into their own apps
3. **Testable** — SDK works standalone without any meeting platform connection
4. **Monetizable** — offer the SDK as a product (Twilio/Stripe model)
5. **Separation of concerns** — AI brain (SDK) is decoupled from platform connectors (plugins)

### SDK Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    MeetMind SDK                          │
├─────────────────────────────────────────────────────────┤
│  Core Layer (the SDK)                                   │
│  ├── meetmind.transcribe()    — STT (Faster-Whisper)    │
│  ├── meetmind.detect_silence() — VAD (Silero)           │
│  ├── meetmind.listen_wake()   — Wake Word (OpenWakeWord)│
│  ├── meetmind.think()         — LLM processing          │
│  ├── meetmind.speak()         — TTS (Coqui XTTS)       │
│  └── meetmind.on_event()      — Event hooks/callbacks   │
├─────────────────────────────────────────────────────────┤
│  Connector Layer (platform plugins — separate packages) │
│  ├── meetmind-zoom        — Zoom RTMS connector         │
│  ├── meetmind-googlemeet  — Google Meet Media API        │
│  ├── meetmind-teams       — MS Teams (future)           │
│  └── meetmind-local       — Mic/speaker (for testing)   │
└─────────────────────────────────────────────────────────┘
```

### Developer Usage Example

```python
from meetmind import MeetMindSDK
from meetmind.connectors import ZoomConnector  # or LocalConnector for testing

# Initialize
sdk = MeetMindSDK(
    llm_model="llama3.1:8b",
    wake_word="hey_meetmind",
    silence_threshold=5.0,  # seconds
)

# Connect to a meeting (or local mic for testing)
connector = ZoomConnector(rtms_credentials="...")
# connector = LocalConnector(device="microphone")  # for testing

# Event-driven callbacks
@sdk.on("transcript")
def on_transcript(text, speaker, timestamp):
    print(f"[{speaker}]: {text}")

@sdk.on("silence_detected")
def on_silence(duration, context):
    suggestion = sdk.think("Suggest a relevant question based on: " + context)
    sdk.speak(suggestion)

@sdk.on("wake_word")
def on_wake(command, context):
    response = sdk.think(command, context=context)
    sdk.speak(response)

# Start listening
sdk.connect(connector)
sdk.run()
```

### Package Structure

```
meetmind/
├── meetmind/
│   ├── __init__.py          # SDK entry point
│   ├── core.py              # MeetMindSDK class
│   ├── transcriber.py       # Faster-Whisper wrapper
│   ├── vad.py               # Silero VAD wrapper
│   ├── wake_word.py         # OpenWakeWord wrapper
│   ├── llm.py               # LLM interface (Ollama/vLLM)
│   ├── tts.py               # Coqui XTTS wrapper
│   └── connectors/
│       ├── base.py          # Abstract connector interface
│       ├── local.py         # Mic/speaker (testing)
│       ├── zoom.py          # Zoom RTMS
│       └── google_meet.py   # Google Meet Media API
├── pyproject.toml
├── README.md
└── examples/
    ├── local_demo.py
    ├── zoom_meeting.py
    └── google_meet.py
```

### SDK vs App Comparison

| | App Only | SDK + App |
|---|---|---|
| Reusability | One-off project | Others can build on it |
| Testing | Need meeting connection | Works standalone |
| Multi-platform | Hardcoded to one platform | Plugin connectors |
| Revenue potential | Service/SaaS only | SDK licensing + SaaS |
| Dev effort | Slightly less | Slightly more (clean interfaces) |

The extra effort to make it an SDK is minimal — it's mostly about clean interfaces and separation. Same code either way, just better organized.

---

## 17. RAG (Retrieval-Augmented Generation) for MeetMind

### What is RAG?
RAG enhances LLM responses by retrieving relevant context from a knowledge base before generating answers. Instead of the LLM relying only on its training data, it searches your stored data (past meetings, documents, company knowledge) and uses that as context.

### Why RAG for MeetMind?

| Without RAG | With RAG |
|---|---|
| LLM only knows current meeting transcript | LLM knows current meeting + all past meetings |
| Can't reference decisions from last week | "In last Tuesday's meeting, you decided X" |
| Generic suggestions | Context-aware suggestions based on team history |
| No institutional knowledge | Recalls action items, deadlines, who owns what |
| Forgets after meeting ends | Persistent memory across all meetings |

### How RAG Fits MeetMind Architecture

```
[Current Meeting Audio] → STT → Transcript
                                    ↓
                         ┌──────────────────────┐
                         │   RAG Pipeline        │
                         │                      │
                         │  1. Embed transcript  │
                         │  2. Query vector DB   │ ← Past meetings, docs, action items
                         │  3. Retrieve context  │
                         │  4. Feed to LLM       │
                         └──────────────────────┘
                                    ↓
                         [LLM generates response with full context]
                                    ↓
                         TTS / Zoom App Panel
```

### Use Cases in MeetMind

1. **Cross-meeting memory** — "Last meeting you discussed X, here's the update status"
2. **Action item tracking** — "3 action items from last sprint are still open"
3. **Document-grounded answers** — "According to the PRD shared on Monday..."
4. **Meeting search** — "Hey MeetMind, what did we decide about the pricing model?"
5. **Onboarding context** — new team member can ask about past decisions

---

### Open-Source RAG Frameworks

| Tool | Stars | License | What It Does | Best For |
|---|---|---|---|---|
| **LangChain** | 136k | MIT | Agent framework with RAG pipelines, integrations with 300+ tools | Full-featured, production apps |
| **LlamaIndex** | 49.2k | MIT | Data framework for RAG; indexing, retrieval, query engines | Document-heavy RAG, structured data |
| **Haystack** (deepset) | 20k+ | Apache 2.0 | End-to-end NLP/RAG framework | Production pipelines, modular |

### Recommendation: LlamaIndex for MeetMind
- Purpose-built for RAG (LangChain is broader/more complex)
- Simple API: ingest documents → create index → query
- Works with Ollama/local LLMs out of the box
- 300+ integrations (vector stores, LLMs, embeddings)

```python
from llama_index.core import VectorStoreIndex, SimpleDirectoryReader
from llama_index.llms.ollama import Ollama
from llama_index.core import Settings

Settings.llm = Ollama(model="llama3.1:8b")
Settings.embed_model = HuggingFaceEmbedding(model_name="BAAI/bge-small-en-v1.5")

# Index past meeting transcripts
documents = SimpleDirectoryReader("./meeting_transcripts/").load_data()
index = VectorStoreIndex.from_documents(documents)

# Query with current meeting context
query_engine = index.as_query_engine()
response = query_engine.query("What were the action items from last sprint planning?")
```

---

### Open-Source Vector Databases (Storage for RAG)

| Tool | Stars | License | Language | Key Features |
|---|---|---|---|---|
| **ChromaDB** | 27.8k | Apache 2.0 | Python/Rust | Simplest API (4 functions), in-memory or persistent, great for prototyping |
| **Qdrant** | 31.1k | Apache 2.0 | Rust | High-performance, filtering, hybrid search (sparse+dense), gRPC, scalable |
| **Milvus** | 35k+ | Apache 2.0 | Go/C++ | Enterprise-grade, distributed, GPU-accelerated |
| **Weaviate** | 14k+ | BSD-3 | Go | GraphQL API, hybrid search, multi-modal |
| **FAISS** (Meta) | 35k+ | MIT | C++/Python | In-memory, fastest similarity search, no persistence layer |

### Recommendation: ChromaDB (POC) → Qdrant (Production)

**For POC: ChromaDB**
- 4-line API, zero config
- In-memory or persistent with one flag
- Python native, perfect for prototyping

```python
import chromadb

client = chromadb.Client()  # in-memory
collection = client.create_collection("meeting_history")

# Store meeting transcript chunks
collection.add(
    documents=["Sprint planning discussed Q3 priorities...", "Action item: John to deliver API by Friday"],
    metadatas=[{"meeting": "2026-05-01", "speaker": "Alice"}, {"meeting": "2026-05-01", "speaker": "Bob"}],
    ids=["chunk1", "chunk2"],
)

# Query relevant context
results = collection.query(query_texts=["What are the Q3 priorities?"], n_results=3)
```

**For Production: Qdrant**
- High-performance Rust engine
- Payload filtering (filter by date, speaker, meeting type)
- Hybrid search (semantic + keyword)
- Horizontal scaling, distributed deployment
- Docker: `docker run -p 6333:6333 qdrant/qdrant`

---

### Open-Source Embedding Models (for vectorizing text)

| Model | Provider | Dimensions | Quality | Speed |
|---|---|---|---|---|
| **bge-small-en-v1.5** | BAAI | 384 | Good | Fast |
| **bge-base-en-v1.5** | BAAI | 768 | Better | Medium |
| **nomic-embed-text** | Nomic | 768 | Great | Medium |
| **all-MiniLM-L6-v2** | Sentence-Transformers | 384 | Good | Fastest |
| **mxbai-embed-large** | Mixedbread | 1024 | Best | Slower |

All run locally via HuggingFace or Ollama (`ollama pull nomic-embed-text`).

---

### RAG Integration in MeetMind SDK

```python
# In meetmind/rag.py
class MeetMindRAG:
    def __init__(self, vector_db="chroma", embed_model="bge-small-en-v1.5"):
        self.db = chromadb.Client()
        self.collection = self.db.create_collection("meetings")

    def store_transcript(self, meeting_id, chunks, metadata):
        """Store meeting transcript chunks after each meeting"""
        self.collection.add(documents=chunks, metadatas=metadata, ids=[...])

    def retrieve_context(self, query, n_results=5):
        """Retrieve relevant past context for current discussion"""
        return self.collection.query(query_texts=[query], n_results=n_results)

    def augmented_query(self, current_context, question):
        """Combine retrieved context + current meeting for LLM"""
        past_context = self.retrieve_context(question)
        prompt = f"""
        Current meeting context: {current_context}
        Relevant past meetings: {past_context}
        Question: {question}
        """
        return self.llm.generate(prompt)
```

---

### Feasibility Assessment

| Criteria | Assessment |
|---|---|
| **Technical complexity** | Low — ChromaDB is 4 lines, LlamaIndex handles the pipeline |
| **Cost** | Free — all components open source, runs locally |
| **Performance** | Fast — embedding + vector search takes <100ms for thousands of documents |
| **Storage** | Lightweight — 10,000 meeting chunks ≈ 50MB in ChromaDB |
| **Value add** | **High** — transforms MeetMind from a single-meeting tool to a persistent knowledge system |
| **POC effort** | 1-2 days to integrate basic RAG into existing pipeline |

### Conclusion
RAG is **highly feasible** and arguably **essential** for MeetMind's value proposition. Without it, the AI only knows the current meeting. With it, the AI becomes a persistent team memory that gets smarter with every meeting.
