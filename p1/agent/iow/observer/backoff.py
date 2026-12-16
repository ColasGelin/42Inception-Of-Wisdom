"""Exponential backoff: wait 1, 2, 4, 8 ... up to 30 s between retries, back to 1 s after a success."""


class Backoff:
    def __init__(self, start: float = 1.0, maximum: float = 30.0):
        self.start = start
        self.maximum = maximum
        self._next = start

    def next(self) -> float:
        """Return how long to wait now, and double it for the next failure."""
        delay = self._next
        self._next = min(self._next * 2, self.maximum)
        return delay

    def reset(self) -> None:
        self._next = self.start
