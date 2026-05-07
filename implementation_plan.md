# MeetMind POC — Implementation Plan

**Scope:** Local Python POC of the MeetMind core intelligence layer (Agent Core ③ + Knowledge Layer ④) plus a local audio connector. **No external meeting-platform integrations** (Zoom RTMS / Google Meet Media API explicitly excluded).

**Timeline:** 2 weeks.
**Design pattern:** SDK with **Facade** (`MeetMindSDK`) over pluggable subsystems.
**Hardware target:** CPU-only laptop (Intel i7-12700H, 16GB RAM, ~3.5GB free at runtime, no discrete GPU).

---

## 1. Locked Stack

| Concern | Choice | Notes |
|---|---|---|
| **LLM** | **Groq API — Llama 3.1 8B Instant** | Hosted. Free tier, very fast (~hundreds of tokens/s). No local LLM, no fallback — single provider for the POC. |
| **STT** | **Faster-Whisper small (int8)** | ~1.5GB RAM, runs near-real-time on CPU. |
| **Diarization** | **Skipped for v1** (solo speaker confirmed) | Wire WhisperX as Phase-2 hook only. |
| **VAD** | **Silero VAD** | Bundled with Faster-Whisper, near-zero overhead. |
| **Wake word** | **OpenWakeWord** with pretrained `hey_jarvis` model | Custom "hey meetmind" deferred to polish. |
| **TTS** | **Piper TTS** (default voice) | ~200MB, fast on CPU, fully local, open source. |
| **Embeddings** | **all-MiniLM-L6-v2** (sentence-transformers) | ~80MB, 384-dim, fast on CPU. |
| **Vector DB** | **ChromaDB** (persistent client) | 4-line API, file-backed for cross-session memory. |
| **RAG framework** | **LlamaIndex** (thin use) | Used for Query Engine over ChromaDB; we drive ingestion ourselves. |
| **State store** | **SQLite** (stdlib) | sessions, messages, relevance decisions, replies, notes-index. |
| **Audio I/O** | **sounddevice** (mic + speaker) + **soundfile** (WAV replay) | |
| **Process model** | Single Python process, `asyncio` + `threading` for audio | No separate services. |

**RAM budget at runtime:**
Faster-Whisper small (~1.5GB) + Piper (~200MB) + ChromaDB (~150MB) + embeddings model (~100MB) + Python runtime (~500MB) ≈ **~2.5GB**, fits in available 3.5GB with headroom. The LLM runs on Groq's servers — zero local RAM.

---

## 2. Project Layout (facade pattern)

```
meetmind-POC/
├── pyproject.toml
├── implementation_plan.md
├── findings.md
├── README.md
├── .env.example                  # GROQ_API_KEY, OLLAMA_HOST, model names, thresholds
│
├── meetmind/                     # the SDK package
│   ├── __init__.py               # exports MeetMindSDK (the facade)
│   ├── sdk.py                    # MeetMindSDK class — the only public entry
│   ├── config.py                 # Settings dataclass; loads .env
│   ├── types.py                  # Message, RelevanceDecision, Note, etc. (pydantic)
│   │
│   ├── core/                     # ③ Agent Core
│   │   ├── context.py            # ContextListener (rolling 20–50 deque per session)
│   │   ├── relevance.py          # RelevanceEngine (LLM call, structured output)
│   │   ├── responder.py          # ControlledResponse (RAG-augmented LLM call)
│   │   └── orchestrator.py       # Wires Listener → Relevance → Responder → State
│   │
│   ├── knowledge/                # ④ Knowledge Layer
│   │   ├── note_capture.py       # NoteCapture (LLM extracts decisions/actions/points)
│   │   ├── store.py              # KnowledgeDB (Chroma wrapper)
│   │   ├── query_engine.py       # NL post-session query (LlamaIndex)
│   │   └── exporter.py           # Markdown / JSON export
│   │
│   ├── llm/
│   │   ├── client.py             # GroqClient — thin wrapper, generate() + generate_json()
│   │   └── prompts.py            # All prompts in one place
│   │
│   ├── audio/                    # local connector — stand-in for Zoom/Meet
│   │   ├── connector.py          # LocalConnector (facade for mic + speaker)
│   │   ├── stt.py                # FasterWhisperSTT (streaming chunks)
│   │   ├── vad.py                # SileroVADTrigger (silence event emitter)
│   │   ├── wake.py               # OpenWakeWordTrigger (wake event emitter)
│   │   ├── tts.py                # PiperTTS (text → audio → speaker)
│   │   └── source.py             # MicSource, FileReplaySource
│   │
│   ├── output/
│   │   ├── dispatcher.py         # OutputDispatcher (text + tts channels, fan-out)
│   │   ├── text_channel.py       # stdout / log file
│   │   └── tts_channel.py        # delegates to audio.tts
│   │
│   └── state/
│       ├── db.py                 # SQLite connection, schema init, migrations
│       ├── repo.py               # Session, Message, RelevanceLog repositories
│       └── schema.sql
│
├── cli/
│   ├── __main__.py               # `python -m meetmind.cli ...`
│   ├── replay.py                 # replay a WAV/JSON fixture through the SDK
│   ├── live.py                   # live mic demo
│   ├── query.py                  # post-session NL query
│   └── export.py                 # export notes to MD/JSON
│
├── fixtures/
│   ├── sprint_planning.json      # transcript-only fixture — drives the SDK directly, skips STT
│   └── followup_meeting.json     # second session referencing first (cross-session memory test)
│   # WAV fixtures added in Week 2 once audio path is in (recorded ad-hoc, not committed)
│
├── data/                         # gitignored runtime data
│   ├── meetmind.sqlite
│   └── chroma/
│
└── tests/
    ├── test_relevance.py
    ├── test_note_capture.py
    ├── test_rag_retrieval.py
    ├── test_orchestrator.py
    └── test_facade.py
```

---

## 3. Facade — Public API

The `MeetMindSDK` class is the **only thing user code touches**. Everything else is internal.

```python
class MeetMindSDK:
    def __init__(self, config: Settings | None = None): ...

    # session lifecycle
    def start_session(self, session_id: str | None = None) -> str: ...
    def end_session(self, session_id: str) -> SessionSummary: ...

    # message ingest (the hot path — called by the connector)
    async def ingest(self, msg: Message) -> RelevanceDecision: ...
    async def on_silence(self, session_id: str, duration_s: float) -> None: ...
    async def on_wake_word(self, session_id: str) -> None: ...

    # knowledge / RAG
    def query(self, question: str, session_id: str | None = None) -> QueryResult: ...
    def export(self, session_id: str, fmt: Literal["md", "json"]) -> str: ...

    # event subscription (Observer pattern alongside facade)
    def on(self, event: Literal["transcript", "decision", "reply", "note"], handler): ...

    # connector binding
    def attach_connector(self, connector: BaseConnector) -> None: ...
    def run(self) -> None: ...     # blocks; runs the connector loop
```

**Internally** `MeetMindSDK` composes:
- `Orchestrator` (core) — owns `ContextListener`, `RelevanceEngine`, `ControlledResponse`
- `KnowledgeService` — owns `NoteCapture`, `KnowledgeDB`, `QueryEngine`, `Exporter`
- `GroqClient` (single hosted LLM — no swapping/fallback in this POC)
- `OutputDispatcher`
- `StateRepository`

User code only sees the facade. Subsystems are swappable behind the facade — exactly what makes a "later swap to Zoom RTMS" a clean change.

---

## 4. Data Model

### SQLite (state)
```sql
CREATE TABLE sessions (
    id TEXT PRIMARY KEY,
    started_at TIMESTAMP,
    ended_at TIMESTAMP,
    metadata JSON
);

CREATE TABLE messages (
    id TEXT PRIMARY KEY,
    session_id TEXT REFERENCES sessions(id),
    speaker TEXT,
    text TEXT,
    ts TIMESTAMP,
    trigger_type TEXT  -- 'message' | 'silence' | 'wake_word'
);

CREATE TABLE relevance_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT REFERENCES messages(id),
    respond BOOLEAN,
    score REAL,
    reason TEXT,
    mode TEXT,           -- 'reactive' | 'passive' | 'wake'
    decided_at TIMESTAMP
);

CREATE TABLE replies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT REFERENCES messages(id),
    text TEXT,
    spoken BOOLEAN,
    rag_chunks_used JSON,
    generated_at TIMESTAMP
);

CREATE TABLE notes_index (
    chroma_id TEXT PRIMARY KEY,
    session_id TEXT,
    kind TEXT,           -- 'decision' | 'action' | 'key_point'
    text TEXT,
    speaker TEXT,
    captured_at TIMESTAMP
);
```

### ChromaDB collections
- `notes` — every captured note, embedded; metadata: `session_id`, `kind`, `speaker`, `ts`.
- One persistent collection across sessions → that's how cross-session memory works.

---

## 5. Subsystem Design (key contracts)

### 5.1 Context Listener — `core/context.py`
- Per-session `deque(maxlen=50)` of `Message`.
- `snapshot(session_id) → list[Message]` returns the current window.
- Pure in-memory; rebuilt from SQLite on session resume.

### 5.2 Relevance Engine — `core/relevance.py`
- Single LLM call with structured-JSON output:
```json
{
  "respond": true,
  "score": 0.82,
  "reason": "Direct question to the team about pricing — agent has prior decision in memory",
  "mode": "reactive"
}
```
- Modes:
  - `reactive` — incoming message. Threshold default `0.6`.
  - `passive` — silence trigger. Threshold default `0.8` (higher bar).
  - `wake` — wake word. Always `respond=true` (bypasses threshold).
- Prompt includes: rolling context, latest message, a short list of "respond when…" criteria.

### 5.3 Controlled Response — `core/responder.py`
- Steps:
  1. Embed the latest message + recent context summary.
  2. Query Chroma `notes` collection (top-k=5, optional metadata filter on `session_id` for current-session-only mode).
  3. Build prompt: `[system rules] + [retrieved notes] + [rolling context] + [latest message]`.
  4. LLM call → reply text.
  5. Hand to `OutputDispatcher` (text log + TTS).
- This is the **RAG loop**. RAG is on by default; can be disabled via `Settings.rag_enabled=False` for ablation testing.

### 5.4 Note Capture — `knowledge/note_capture.py`
- Triggered every N messages (default 10) **or** on a `silence` event **or** on `end_session`.
- LLM call, structured JSON output:
```json
{
  "decisions": [{"text": "...", "speaker": "..."}],
  "actions": [{"text": "...", "owner": "...", "due": "..."}],
  "key_points": [{"text": "..."}]
}
```
- Each item → embed → upsert to Chroma `notes`. Mirrored to `notes_index` SQLite table for fast listing.

### 5.5 Query Engine — `knowledge/query_engine.py`
- LlamaIndex `VectorStoreIndex` over the same Chroma collection.
- `query(question, session_id=None)` — `session_id=None` means "search across all sessions" (cross-session memory).
- Returns `QueryResult{ answer, source_notes }`.

### 5.6 Audio subsystem
- `MicSource` (sounddevice InputStream, 16kHz mono, 30ms frames) and `FileReplaySource` (reads WAV at real-time pace) emit identical audio frames.
- `FasterWhisperSTT` consumes frames in 2–5s windows, emits transcripts → `MeetMindSDK.ingest()`.
- `SileroVADTrigger` runs in parallel on the same frame stream, emits `silence` event after configurable threshold (default 5s) → `MeetMindSDK.on_silence()`.
- `OpenWakeWordTrigger` runs in parallel, emits `wake_word` event → `MeetMindSDK.on_wake_word()`.
- `PiperTTS` consumes reply text → audio → speaker.

### 5.7 Output Dispatcher
- Fan-out to channels. POC ships `TextChannel` (stdout + log) and `TTSChannel`. Both run on every reply by default.

---

## 6. Milestones (2 weeks)

### Week 1 — Intelligence skeleton (text-only, no audio)
Goal at end of week 1: replay a JSON transcript fixture; agent decides when to respond, generates RAG-augmented replies, captures notes. Everything text-in/text-out. RAG cross-session memory works.

| # | Milestone | Days | Deliverable |
|---|---|---|---|
| **M1** | Scaffolding | 0.5 | `pyproject.toml`, package layout, `Settings`, `.env.example`, SQLite schema init, ChromaDB persistent client init, logging setup. |
| **M2** | Groq client + JSON fixtures | 0.5 | `GroqClient` with `generate()` + `generate_json()` (Pydantic-validated); two JSON transcript fixtures authored (`sprint_planning.json`, `followup_meeting.json`) with deliberate cross-session callbacks. |
| **M3** | State + Context Listener | 1 | SQLite repos; `ContextListener` with rolling deque; session lifecycle. Tests: messages persist, snapshot returns last N. |
| **M4** | Relevance Engine | 1.5 | Prompt + structured output; threshold logic; unit tests on synthetic conversations (small talk → NO; direct Q → YES; etc.). |
| **M5** | Note Capture + Knowledge DB | 1 | Note Capture LLM call; Chroma upsert; embedding pipeline; `notes_index` mirror. Test: ingest a fixture, inspect Chroma. |
| **M6** | Controlled Response w/ RAG | 1.5 | Retrieval from Chroma; RAG-augmented prompt; integration test: cross-session memory (session A note retrieved in session B). |
| **End-of-week-1 demo** | `python -m meetmind.cli replay fixtures/sprint_planning.json` — prints transcript, decisions+reasons, replies. Then `python -m meetmind.cli query "what did we decide about pricing?"` works. |

### Week 2 — Audio + triggers + polish
Goal at end of week 2: live mic demo, silence-triggered passive suggestions, wake-word triggered Q&A, replies spoken via Piper, cross-session memory still works, exports work.

| # | Milestone | Days | Deliverable |
|---|---|---|---|
| **M7** | STT pipeline | 1.5 | `FasterWhisperSTT` with `MicSource` and `FileReplaySource`; backpressure handled; transcripts flow into `SDK.ingest()`. |
| **M8** | VAD silence trigger | 0.5 | `SileroVADTrigger`; `on_silence` path triggers passive Relevance check. |
| **M9** | Wake word | 1 | `OpenWakeWordTrigger` with pretrained `hey_jarvis`; `on_wake_word` forces a response. |
| **M10** | TTS output | 1 | `PiperTTS` + `OutputDispatcher` fan-out; replies are spoken. End-to-end voice loop works on mic. |
| **M11** | Query Engine + Export | 1 | LlamaIndex over Chroma; `cli query` and `cli export` commands; Markdown + JSON export verified. |
| **M12** | Polish + cross-session demo + README | 1 | Two-fixture cross-session memory demo; README with run instructions; record a screen-cap demo. |

**Buffer:** 1 day across the 2 weeks for integration friction. If wake-word or TTS slips, the text-only demo from M6 is already shippable as a fallback.

---

## 7. Configuration (defaults)

`.env.example`:
```
GROQ_API_KEY=...
GROQ_MODEL=llama-3.1-8b-instant
GROQ_TIMEOUT_S=15
GROQ_MAX_RETRIES=3

STT_MODEL=small
STT_COMPUTE_TYPE=int8
WAKE_WORD=hey_jarvis
SILENCE_THRESHOLD_S=5

RELEVANCE_THRESHOLD_REACTIVE=0.6
RELEVANCE_THRESHOLD_PASSIVE=0.8
CONTEXT_WINDOW=30
NOTE_CAPTURE_EVERY_N=10

RAG_ENABLED=true
RAG_TOP_K=5

DATA_DIR=./data
CHROMA_PATH=./data/chroma
SQLITE_PATH=./data/meetmind.sqlite
```

---

## 8. Risks & Mitigations

| Risk | Mitigation |
|---|---|
| **RAM exhaustion** running everything locally | LLM is hosted (Groq) — zero local LLM RAM. Only STT + TTS + Chroma + embeddings local, fits comfortably. |
| **Faster-Whisper too slow on CPU** for live mic | Use `small` int8; if still too slow, fall back to `base` int8. File-replay path always works for demo. |
| **Wake word false positives** | Use the most distinctive pretrained model (`hey_jarvis`); confidence threshold tuned conservatively. |
| **Relevance Engine over-triggers** | Log every decision with reason; tune threshold + prompt; add ablation test set. |
| **Groq API outage / rate limit / latency spike** | Per `.env`: configurable timeout + retries with exponential backoff. On hard failure, surface the error and skip the turn (agent stays silent rather than blocking). No hidden fallback — if Groq is down, the demo is down. Acceptable POC trade-off; document in README. |
| **Network required at all times** | Documented as a known constraint. Live mic demo and any LLM-driven action need internet. Embedding/STT/TTS/RAG retrieval still work offline (useful for partial demos). |
| **RAG returns irrelevant notes** | Cap top-k=5; metadata-filter by session for current-session-first retrieval; show retrieved notes in logs for transparency. |
| **Audio device access issues on Linux** | Document PulseAudio / PipeWire setup; provide file-replay path as the always-works alternative. |

---

## 9. Out of Scope (POC)

- ❌ Zoom RTMS, Google Meet Media API, MS Teams — any external meeting platform connector
- ❌ REST API surface (`should_respond()`, `process_message()`, `get_summary()` HTTP endpoints) — the facade exposes them as Python methods only; HTTP shell is a thin add-on later
- ❌ Multi-speaker diarization (solo confirmed for v1; WhisperX hook left as TODO)
- ❌ Custom-trained "Hey MeetMind" wake word (pretrained `hey_jarvis` for v1)
- ❌ Voice cloning (Piper default voice)
- ❌ Authentication, multi-tenancy
- ❌ GUI / web UI (CLI only)
- ❌ Production scaling, batching, distributed serving
- ❌ Cloud STT / cloud TTS (only the LLM is hosted; everything else is local)
- ❌ Local LLM / LLM fallback path (Groq is the single LLM provider for the POC)

---

## 10. Success Criteria

**Functional**
- Agent stays silent on small talk (≥80% of synthetic small-talk lines → `respond=false`).
- Agent speaks on direct questions and wake-word triggers (≥90% recall on a 20-line test set).
- Notes contain the actual decisions/actions present in fixture transcripts.
- Cross-session memory: query in session B retrieves a note captured in session A.
- Export produces valid Markdown and JSON.

**Performance (CPU laptop)**
- File-replay end-to-end: faster than real-time playback.
- Live mic: STT lag < 3s; reply (text) < 4s after a wake word; reply (spoken) < 6s after a wake word using Groq.
- Memory footprint stays under 4GB resident with Groq path.

**Demo deliverables**
1. `cli replay fixtures/sprint_planning.json` — text-only end-to-end (Week 1 milestone).
2. `cli replay <recorded.wav>` — STT + intelligence + TTS end-to-end on an ad-hoc recording (Week 2).
3. `cli live` — live mic demo with wake word (Week 2).
4. `cli query "..."` — post-session RAG query, spoken answer.
5. `cli export --session <id> --format md` — Markdown notes file.
6. Cross-session demo: run fixture A, then fixture B; query in B retrieves A's notes.

---

## 11. Where RAG Lives (explicit)

RAG is wired into two distinct paths in the design:

1. **Write path (Knowledge Layer, every N messages or on silence/end):**
   `Note Capture (LLM) → embed (MiniLM) → upsert (ChromaDB)`

2. **Read path (every Controlled Response):**
   `latest message + context → embed → query ChromaDB top-k → inject into LLM prompt → reply`

3. **Post-session query path:**
   `NL question → LlamaIndex query engine → Chroma → answer (text or TTS)`

All three share the same `notes` Chroma collection, which is **persistent across sessions**. That persistence is what gives MeetMind its "team memory" property and is the core value RAG adds beyond a single-meeting transcript bot.

---

## 12. Build Order Cheat Sheet

```
M1 → M2 → M3 → M4 (Relevance) ─┐
                M5 (Notes/Chroma) ─┼─→ M6 (Responder w/ RAG) ──→ END OF WEEK 1 DEMO (text)
                                   ┘
M7 (STT) ─→ M8 (VAD) ─→ M9 (Wake) ─→ M10 (TTS) ─→ END OF WEEK 2 (voice)
                                                  M11 (Query/Export) ─→ M12 (Polish)
```

If a milestone slips, the previous milestone's demo is always shippable on its own — every milestone leaves the system in a runnable state.
