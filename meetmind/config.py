from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


def _env_str(key: str, default: str) -> str:
    return os.getenv(key, default)


def _env_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    return int(raw) if raw not in (None, "") else default


def _env_float(key: str, default: float) -> float:
    raw = os.getenv(key)
    return float(raw) if raw not in (None, "") else default


def _env_bool(key: str, default: bool) -> bool:
    raw = os.getenv(key)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    # ----- LLM (Groq) -----
    groq_api_key: str = ""
    groq_model: str = "llama-3.1-8b-instant"
    groq_timeout_s: int = 15
    groq_max_retries: int = 3
    groq_retry_backoff_base: float = 2.0  # seconds, doubled per attempt

    # Per-call generation knobs
    relevance_temperature: float = 0.2
    relevance_max_tokens: int = 256
    responder_temperature: float = 0.4
    responder_max_tokens: int = 400
    notes_temperature: float = 0.2
    notes_max_tokens: int = 800
    query_temperature: float = 0.2
    query_max_tokens: int = 300

    # ----- STT (Faster-Whisper) -----
    stt_model: str = "small"            # tiny | base | small | medium | large
    stt_compute_type: str = "int8"       # int8 | int8_float16 | float16 | float32
    stt_device: str = "cpu"              # cpu | cuda
    stt_language: str = "en"
    stt_beam_size: int = 1
    stt_vad_filter: bool = True
    stt_window_max_s: float = 4.0        # max audio window before forced flush
    stt_window_min_s: float = 1.0        # min audio before flush emits a transcript

    # ----- Audio I/O -----
    audio_sample_rate: int = 16000
    audio_frame_ms: int = 30             # frame size driving VAD/wake/STT feed loop
    audio_input_device: str = ""         # empty → system default
    audio_output_device: str = ""        # empty → system default

    # ----- VAD (Silero) -----
    vad_enabled: bool = True
    silence_threshold_s: float = 5.0
    vad_speech_prob_threshold: float = 0.5

    # ----- Wake word (OpenWakeWord) -----
    wake_enabled: bool = True
    wake_word: str = "hey_jarvis"
    wake_threshold: float = 0.5
    wake_cooldown_s: float = 2.0

    # ----- TTS (Piper) -----
    tts_enabled: bool = True
    tts_voice_path: str = ""             # path to a .onnx Piper voice; empty → text-only
    tts_engine: str = "piper"            # piper | elevenlabs

    # ----- TTS (ElevenLabs) -----
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""         # empty → default voice

    # ----- Relevance Engine -----
    demo_mode: bool = False
    relevance_threshold_reactive: float = 0.6
    relevance_threshold_passive: float = 0.8
    context_window: int = 30             # rolling deque size per session
    context_prompt_max_chars: int = 2000

    # ----- Note Capture -----
    note_capture_every_n: int = 10
    note_capture_on_silence: bool = True
    note_capture_on_end: bool = True
    note_transcript_max_chars: int = 4000

    # ----- RAG / Knowledge -----
    rag_enabled: bool = True
    rag_top_k: int = 5
    rag_current_session_only: bool = False  # if true, retrieval is scoped to the active session
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_use_default_onnx: bool = True  # fall back to Chroma's bundled ONNX if ST not installed
    chroma_collection: str = "notes"
    chroma_telemetry: bool = False

    # ----- State / Storage -----
    data_dir: Path = field(default_factory=lambda: Path("./data"))
    chroma_path: Path = field(default_factory=lambda: Path("./data/chroma"))
    sqlite_path: Path = field(default_factory=lambda: Path("./data/meetmind.sqlite"))
    sqlite_busy_timeout_ms: int = 5000
    sqlite_wal: bool = True

    # ----- API (FastAPI / uvicorn) -----
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_cors_origins: str = "*"          # comma-separated list, "*" = allow all
    api_auth_token: str = ""             # if set, require Bearer header

    # ----- LiveKit -----
    livekit_url: str = ""                # ws://localhost:7880
    livekit_api_key: str = ""
    livekit_api_secret: str = ""

    # ----- Recall.ai -----
    recall_api_key: str = ""
    recall_region: str = "us-east-1"     # us-east-1 | us-west-2 | eu-central-1 | ap-northeast-1
    recall_webhook_url: str = ""         # public URL for webhooks (e.g. ngrok)
    recall_webhook_port: int = 8765       # local port for webhook server

    # ----- Vexa -----
    vexa_api_key: str = ""
    vexa_api_base: str = "http://localhost:8056"  # self-hosted or https://api.cloud.vexa.ai

    # ----- Logging -----
    log_level: str = "INFO"
    log_file: str = ""                   # empty → stderr only
    log_format: str = "text"             # text | json

    @classmethod
    def from_env(cls, env_file: str | os.PathLike | None = ".env") -> "Settings":
        if env_file:
            load_dotenv(env_file, override=False)
        return cls(
            # LLM
            groq_api_key=_env_str("GROQ_API_KEY", ""),
            groq_model=_env_str("GROQ_MODEL", "llama-3.1-8b-instant"),
            groq_timeout_s=_env_int("GROQ_TIMEOUT_S", 15),
            groq_max_retries=_env_int("GROQ_MAX_RETRIES", 3),
            groq_retry_backoff_base=_env_float("GROQ_RETRY_BACKOFF_BASE", 2.0),
            relevance_temperature=_env_float("RELEVANCE_TEMPERATURE", 0.2),
            relevance_max_tokens=_env_int("RELEVANCE_MAX_TOKENS", 256),
            responder_temperature=_env_float("RESPONDER_TEMPERATURE", 0.4),
            responder_max_tokens=_env_int("RESPONDER_MAX_TOKENS", 400),
            notes_temperature=_env_float("NOTES_TEMPERATURE", 0.2),
            notes_max_tokens=_env_int("NOTES_MAX_TOKENS", 800),
            query_temperature=_env_float("QUERY_TEMPERATURE", 0.2),
            query_max_tokens=_env_int("QUERY_MAX_TOKENS", 300),
            # STT
            stt_model=_env_str("STT_MODEL", "small"),
            stt_compute_type=_env_str("STT_COMPUTE_TYPE", "int8"),
            stt_device=_env_str("STT_DEVICE", "cpu"),
            stt_language=_env_str("STT_LANGUAGE", "en"),
            stt_beam_size=_env_int("STT_BEAM_SIZE", 1),
            stt_vad_filter=_env_bool("STT_VAD_FILTER", True),
            stt_window_max_s=_env_float("STT_WINDOW_MAX_S", 4.0),
            stt_window_min_s=_env_float("STT_WINDOW_MIN_S", 1.0),
            # Audio
            audio_sample_rate=_env_int("AUDIO_SAMPLE_RATE", 16000),
            audio_frame_ms=_env_int("AUDIO_FRAME_MS", 30),
            audio_input_device=_env_str("AUDIO_INPUT_DEVICE", ""),
            audio_output_device=_env_str("AUDIO_OUTPUT_DEVICE", ""),
            # VAD
            vad_enabled=_env_bool("VAD_ENABLED", True),
            silence_threshold_s=_env_float("SILENCE_THRESHOLD_S", 5.0),
            vad_speech_prob_threshold=_env_float("VAD_SPEECH_PROB_THRESHOLD", 0.5),
            # Wake
            wake_enabled=_env_bool("WAKE_ENABLED", True),
            wake_word=_env_str("WAKE_WORD", "hey_jarvis"),
            wake_threshold=_env_float("WAKE_THRESHOLD", 0.5),
            wake_cooldown_s=_env_float("WAKE_COOLDOWN_S", 2.0),
            # TTS
            tts_enabled=_env_bool("TTS_ENABLED", True),
            tts_voice_path=_env_str("TTS_VOICE_PATH", ""),
            tts_engine=_env_str("TTS_ENGINE", "piper"),
            elevenlabs_api_key=_env_str("ELEVENLABS_API_KEY", ""),
            elevenlabs_voice_id=_env_str("ELEVENLABS_VOICE_ID", ""),
            # Relevance
            demo_mode=_env_bool("DEMO_MODE", False),
            relevance_threshold_reactive=_env_float("RELEVANCE_THRESHOLD_REACTIVE", 0.6),
            relevance_threshold_passive=_env_float("RELEVANCE_THRESHOLD_PASSIVE", 0.8),
            context_window=_env_int("CONTEXT_WINDOW", 30),
            context_prompt_max_chars=_env_int("CONTEXT_PROMPT_MAX_CHARS", 2000),
            # Notes
            note_capture_every_n=_env_int("NOTE_CAPTURE_EVERY_N", 10),
            note_capture_on_silence=_env_bool("NOTE_CAPTURE_ON_SILENCE", True),
            note_capture_on_end=_env_bool("NOTE_CAPTURE_ON_END", True),
            note_transcript_max_chars=_env_int("NOTE_TRANSCRIPT_MAX_CHARS", 4000),
            # RAG
            rag_enabled=_env_bool("RAG_ENABLED", True),
            rag_top_k=_env_int("RAG_TOP_K", 5),
            rag_current_session_only=_env_bool("RAG_CURRENT_SESSION_ONLY", False),
            embedding_model=_env_str(
                "EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
            ),
            embedding_use_default_onnx=_env_bool("EMBEDDING_USE_DEFAULT_ONNX", True),
            chroma_collection=_env_str("CHROMA_COLLECTION", "notes"),
            chroma_telemetry=_env_bool("CHROMA_TELEMETRY", False),
            # Storage
            data_dir=Path(_env_str("DATA_DIR", "./data")),
            chroma_path=Path(_env_str("CHROMA_PATH", "./data/chroma")),
            sqlite_path=Path(_env_str("SQLITE_PATH", "./data/meetmind.sqlite")),
            sqlite_busy_timeout_ms=_env_int("SQLITE_BUSY_TIMEOUT_MS", 5000),
            sqlite_wal=_env_bool("SQLITE_WAL", True),
            # API
            api_host=_env_str("API_HOST", "0.0.0.0"),
            api_port=_env_int("API_PORT", 8000),
            api_cors_origins=_env_str("API_CORS_ORIGINS", "*"),
            api_auth_token=_env_str("API_AUTH_TOKEN", ""),
            # LiveKit
            livekit_url=_env_str("LIVEKIT_URL", ""),
            livekit_api_key=_env_str("LIVEKIT_API_KEY", ""),
            livekit_api_secret=_env_str("LIVEKIT_API_SECRET", ""),
            # Recall.ai
            recall_api_key=_env_str("RECALL_API_KEY", ""),
            recall_region=_env_str("RECALL_REGION", "us-east-1"),
            recall_webhook_url=_env_str("RECALL_WEBHOOK_URL", ""),
            recall_webhook_port=_env_int("RECALL_WEBHOOK_PORT", 8765),
            # Vexa
            vexa_api_key=_env_str("VEXA_API_KEY", ""),
            vexa_api_base=_env_str("VEXA_API_BASE", "http://localhost:8056"),
            # Logging
            log_level=_env_str("LOG_LEVEL", "INFO"),
            log_file=_env_str("LOG_FILE", ""),
            log_format=_env_str("LOG_FORMAT", "text"),
        )

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.chroma_path.mkdir(parents=True, exist_ok=True)
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)
