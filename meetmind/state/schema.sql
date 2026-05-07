CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    started_at TIMESTAMP NOT NULL,
    ended_at TIMESTAMP,
    title TEXT,
    participants TEXT,   -- JSON array of names e.g. '["Alice","Bob"]'
    metadata TEXT
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    speaker TEXT,
    text TEXT NOT NULL,
    ts TIMESTAMP NOT NULL,
    trigger_type TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session_ts ON messages(session_id, ts);

CREATE TABLE IF NOT EXISTS relevance_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT REFERENCES messages(id),
    respond INTEGER NOT NULL,
    score REAL NOT NULL,
    reason TEXT,
    mode TEXT NOT NULL,
    decided_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_relevance_message ON relevance_decisions(message_id);

CREATE TABLE IF NOT EXISTS replies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT REFERENCES messages(id),
    text TEXT NOT NULL,
    spoken INTEGER NOT NULL DEFAULT 0,
    rag_chunks_used TEXT,
    generated_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_replies_message ON replies(message_id);

CREATE TABLE IF NOT EXISTS notes_index (
    chroma_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    speaker TEXT,
    captured_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_session ON notes_index(session_id);
CREATE INDEX IF NOT EXISTS idx_notes_kind ON notes_index(kind);
CREATE UNIQUE INDEX IF NOT EXISTS uq_notes_dedup ON notes_index(session_id, kind, text);
