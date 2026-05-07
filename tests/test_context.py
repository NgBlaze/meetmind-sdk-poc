from __future__ import annotations

from meetmind.core.context import ContextListener
from meetmind.types import Message


def _msg(text: str, sid: str = "s1") -> Message:
    return Message(session_id=sid, text=text)


def test_context_window_caps_size():
    cl = ContextListener(window=3)
    for i in range(5):
        cl.add(_msg(f"m{i}"))
    snap = cl.snapshot("s1")
    assert [m.text for m in snap] == ["m2", "m3", "m4"]


def test_context_per_session_isolated():
    cl = ContextListener(window=10)
    cl.add(_msg("a", sid="s1"))
    cl.add(_msg("b", sid="s2"))
    assert [m.text for m in cl.snapshot("s1")] == ["a"]
    assert [m.text for m in cl.snapshot("s2")] == ["b"]


def test_hydrate_keeps_last_n():
    cl = ContextListener(window=2)
    cl.hydrate("s1", [_msg("x"), _msg("y"), _msg("z")])
    assert [m.text for m in cl.snapshot("s1")] == ["y", "z"]


def test_format_for_prompt():
    cl = ContextListener(window=10)
    cl.add(Message(session_id="s1", speaker="Alice", text="hello"))
    cl.add(Message(session_id="s1", speaker="Bob", text="hi"))
    out = cl.format_for_prompt("s1")
    assert "Alice: hello" in out
    assert "Bob: hi" in out
