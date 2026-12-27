"""Detector: turns raw signals into events, and drops repeats.

Pure logic, no Docker and no network, so it is fully unit-tested (tests/test_detector.py).
The watchers call it from the event loop:

    on_log_line(line)                 a log line from the target
    on_start() / on_exit(code)        container lifecycle, from Docker events
    on_http(path, status, error)      one HTTP probe result

P3 calls heal_restart() just before it restarts the target: see its docstring.

Two ideas (see grilling.md):
    kind       = HOW the problem showed up  (exit, log_pattern, restart_loop, http)
    signature  = WHAT the problem is        (ModuleNotFoundError:requests)
Each (level, kind, signature) is published once per window; the same bug seen through
four kinds gives four events that share one signature, so P3 heals it once.
"""

import re
import time
from collections import deque
from typing import Callable, Optional

from iow.events import Event

# The last line of a Python traceback: "ModuleNotFoundError: No module named 'requests'"
EXCEPTION_LINE = re.compile(r"^(?P<type>[A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt))(?::\s*(?P<msg>.*))?$")
TRACEBACK_START = "Traceback (most recent call last)"
FILE_LINE = re.compile(r'File "(?P<path>[^"]+)"')
QUOTED = re.compile(r"""['"]([^'"]+)['"]""")


def signature_from_exception(exc_type: str, message: str, last_file: Optional[str] = None) -> str:
    """Build a stable signature: the exception type plus the most specific detail available."""
    quoted = QUOTED.search(message or "")
    if quoted:                                   # No module named 'requests' -> requests
        detail = quoted.group(1)
    elif last_file:                              # SyntaxError in /app/items.py -> items.py
        detail = last_file.rsplit("/", 1)[-1]
    else:                                        # digits vary between runs, so they are masked
        detail = re.sub(r"\d+", "#", (message or "").strip())[:60]
    return f"{exc_type.rsplit('.', 1)[-1]}:{detail}"


class Detector:
    def __init__(self, cfg: dict, publish: Callable[[Event], None], clock: Callable[[], float] = time.time):
        self.cfg = cfg
        self.publish = publish
        self.clock = clock
        self.patterns = [re.compile(p) for p in cfg["error_patterns"]]
        self.ring = deque(maxlen=cfg["log_buffer_lines"])   # last N log lines, oldest falls off
        self.last_seen: dict[tuple, float] = {}              # (level, kind, signature) -> last publish time
        self.restarts: deque[float] = deque()                # start times that followed a crash
        self.last_error: Optional[tuple[str, float]] = None  # (signature, when) of the latest error in the logs
        self.last_exit_code: Optional[int] = None
        self.http_failures: dict[str, int] = {}              # path -> failed probes in a row
        self._died = False
        self._in_traceback = False
        self._traceback_file: Optional[str] = None
        self.crashes_seen = 0
        self._heal_called: Optional[float] = None            # when P3 announced a restart, until it happens
        self._ignore_before = 0.0                            # logs and exits older than this are the old code's

    def reconfigure(self) -> None:
        """Apply a live config reload: cfg is already updated in place; rebuild what was derived from it."""
        self.patterns = [re.compile(p) for p in self.cfg["error_patterns"]]
        if self.ring.maxlen != self.cfg["log_buffer_lines"]:
            self.ring = deque(self.ring, maxlen=self.cfg["log_buffer_lines"])

    # --- called by P3 --------------------------------------------------------

    def heal_restart(self) -> None:
        """P3 calls this just before it restarts the target to test a patch.

        Until the target starts again, nothing is reported: the code being replaced may still crash.
        At the start, the detector forgets every past crash. So any crash event P3 receives after
        that comes from the NEW code, even if it is the same bug as before (dedup would hide it).
        If no start arrives within heal_restart_timeout_s, normal reporting resumes.
        """
        self._heal_called = self.clock()

    def _waiting_for_heal(self) -> bool:
        return (self._heal_called is not None
                and self.clock() - self._heal_called < self.cfg["heal_restart_timeout_s"])

    def _forget_crashes(self, started_at: float) -> None:
        self._heal_called = None
        self._ignore_before = started_at
        # Suggestions are kept: a 404 is not what P3 is healing, no need to show it again.
        self.last_seen = {key: ts for key, ts in self.last_seen.items() if key[0] == "suggestion"}
        self.restarts.clear()
        self.last_error = self.last_exit_code = None
        self._died = self._in_traceback = False

    # --- inputs --------------------------------------------------------------
    # `at` is Docker's own time for the line or the event: both can reach us late.

    def on_log_line(self, line: str, at: Optional[float] = None) -> None:
        line = line.rstrip("\n")
        self.ring.append(line)
        if at is not None and at < self._ignore_before:
            return                                         # written by the code P3 just replaced
        text = line.strip()

        if text.startswith(TRACEBACK_START):
            self._in_traceback, self._traceback_file = True, None
            return
        if self._in_traceback:
            file_match = FILE_LINE.search(text)
            if file_match:
                self._traceback_file = file_match.group("path")
            exc = EXCEPTION_LINE.match(text)
            if not exc:
                return                                     # still inside the traceback
            self._in_traceback = False
            self._report_log(signature_from_exception(exc["type"], exc["msg"], self._traceback_file), text)
            return

        if not any(p.search(line) for p in self.patterns):
            return
        exc = EXCEPTION_LINE.match(text)
        if exc:
            sig = signature_from_exception(exc["type"], exc["msg"])
        else:
            sig = "log:" + re.sub(r"\d+", "#", text)[:60]
        self._report_log(sig, text)

    def on_start(self, at: Optional[float] = None) -> None:
        at = self.clock() if at is None else at
        self.http_failures.clear()                         # the target is booting: count failed probes from zero
        if self._waiting_for_heal() and at >= self._heal_called:
            self._forget_crashes(at)
            return
        if not self._died:
            return                                         # a first start is not a restart
        self._died = False
        now = self.clock()
        self.restarts.append(now)
        window = self.cfg["restart_loop"]["window_s"]
        while self.restarts and now - self.restarts[0] > window:
            self.restarts.popleft()
        if len(self.restarts) >= self.cfg["restart_loop"]["count"]:
            self._emit("crash", "restart_loop", self._current_signature(f"exit:{self.last_exit_code}"),
                       f"{len(self.restarts)} restarts in {window}s", exit_code=self.last_exit_code)

    def on_die(self, exit_code: int) -> None:
        """Called at once when Docker reports the death, so the next start counts as a restart.

        The exit EVENT comes later (on_exit, delayed by the watcher) to let the traceback arrive first.
        """
        self.last_exit_code = exit_code
        if exit_code != 0:
            self._died = True

    def on_exit(self, exit_code: int, at: Optional[float] = None) -> None:
        if at is not None and at < self._ignore_before:
            return                                         # the old code's death, reported after the heal restart
        self.on_die(exit_code)
        if exit_code == 0:
            return                                         # a clean stop is not a crash
        self._emit("crash", "exit", self._current_signature(f"exit:{exit_code}"),
                   f"container exited with code {exit_code}", exit_code=exit_code)

    def on_http(self, path: str, status: Optional[int], error: Optional[str]) -> None:
        if error or (status is not None and status >= 500):
            # One failed probe can be a target still booting: wait for N in a row on this URL.
            self.http_failures[path] = self.http_failures.get(path, 0) + 1
            if self.http_failures[path] < self.cfg["http_failure_threshold"]:
                return
            # refused / timeout concern the whole server, so the fallback has no path; a 5xx is per URL.
            fallback = f"http:{error}" if error else f"http:{status}:{path}"
            reason = error or str(status)
            self._emit("crash", "http", self._current_signature(fallback),
                       f"GET {path} -> {reason}", http_status=status, url=path)
            return
        self.http_failures[path] = 0
        if status is not None and 400 <= status < 500:
            self._emit("suggestion", "http", f"http:{status}:{path}",
                       f"GET {path} -> {status}", http_status=status, url=path)

    # --- internals -----------------------------------------------------------

    def _report_log(self, sig: str, text: str) -> None:
        self.last_error = (sig, self.clock())
        self._emit("crash", "log_pattern", sig, text[:200])

    def _current_signature(self, fallback: str) -> str:
        """The latest error seen in the logs, if recent; otherwise a signature built from plain facts."""
        if self.last_error and self.clock() - self.last_error[1] <= self.cfg["dedup_window_s"]:
            return self.last_error[0]
        return fallback

    def _emit(self, level: str, kind: str, signature: str, detail: str, **extra) -> Optional[Event]:
        if self._waiting_for_heal():
            return None                                    # the old code is about to be replaced
        now = self.clock()
        window = self.cfg["suggestion_window_s"] if level == "suggestion" else self.cfg["dedup_window_s"]
        key = (level, kind, signature)
        if key in self.last_seen and now - self.last_seen[key] < window:
            return None                                    # same problem, already reported: stay quiet
        self.last_seen[key] = now
        if level == "crash":
            self.crashes_seen += 1
        excerpt = list(self.ring)[-self.cfg["log_excerpt_lines"]:]
        event = Event(level=level, kind=kind, signature=signature, detail=detail,
                      ts=now, log_excerpt=excerpt, **extra)
        self.publish(event)
        return event
