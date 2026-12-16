"""EventBus: the "group chat" between the Observer and everyone who listens.

publish(event) copies the event into every subscriber's own queue, so the dashboard
and P3 never steal events from each other. It also keeps the last N events, so a
dashboard tab opened late can show what happened before.

Not thread-safe on purpose: call it only from the event loop. Threads hand work to
the loop with loop.call_soon_threadsafe(...) instead of calling publish() directly.
"""

import asyncio
from collections import deque


class EventBus:
    def __init__(self, history_size: int = 200, queue_size: int = 1000):
        self._history = deque(maxlen=history_size)   # ring buffer: oldest falls off
        self._queue_size = queue_size
        self._subscribers: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        """Join the chat: returns your own inbox. Read it with `await inbox.get()`."""
        inbox = asyncio.Queue(maxsize=self._queue_size)
        self._subscribers.add(inbox)
        return inbox

    def unsubscribe(self, inbox: asyncio.Queue) -> None:
        self._subscribers.discard(inbox)

    def publish(self, event) -> None:
        """Post one event: it is copied into every inbox. Never blocks."""
        self._history.append(event)
        for inbox in self._subscribers:
            if inbox.full():
                # A subscriber that stopped reading loses its oldest event, never blocks the others.
                inbox.get_nowait()
            inbox.put_nowait(event)

    def history(self) -> list:
        """The last N events, oldest first."""
        return list(self._history)


# The one event bus of the agent process. P1 publishes; dashboard, P2 and P3 subscribe.
bus = EventBus()

# Live log lines of the target, for the dashboard. History = the last 500 lines.
log_bus = EventBus(history_size=500)
