from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Event:
    kind: str
    timestamp: datetime = field(default_factory=datetime.now)
    payload: dict = field(default_factory=dict)


_event_queue: asyncio.Queue[Event] | None = None


def _get_queue() -> asyncio.Queue[Event]:
    global _event_queue
    if _event_queue is None:
        _event_queue = asyncio.Queue(maxsize=1000)
    return _event_queue


def emit(kind: str, **payload) -> None:
    """sync 컨텍스트용 emit. 모듈 A/B/C에서 호출."""
    queue = _get_queue()
    event = Event(kind=kind, payload=payload)
    try:
        queue.put_nowait(event)
    except asyncio.QueueFull:
        try:
            queue.get_nowait()
            queue.put_nowait(event)
        except (asyncio.QueueEmpty, asyncio.QueueFull):
            pass


async def consume() -> Event:
    """async 컨텍스트용 consume. TUI 메인 루프에서 호출."""
    return await _get_queue().get()
