from iow.config import DEFAULTS
from iow.observer.detector import Detector, signature_from_exception

IMPORT_TRACEBACK = [
    "Traceback (most recent call last):",
    '  File "/app/main.py", line 3, in <module>',
    "    import requests",
    "ModuleNotFoundError: No module named 'requests'",
]


class FakeClock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def make_detector():
    events, clock = [], FakeClock()
    det = Detector(DEFAULTS["observer"], publish=events.append, clock=clock)
    return det, events, clock


def crash_once(det, clock):
    for line in IMPORT_TRACEBACK:
        det.on_log_line(line)
    clock.advance(0.1)
    det.on_exit(1)
    clock.advance(1)
    det.on_start()


# --- signatures -----------------------------------------------------------

def test_signature_uses_the_quoted_name():
    assert signature_from_exception("ModuleNotFoundError", "No module named 'requests'") == "ModuleNotFoundError:requests"
    assert signature_from_exception("KeyError", "'DATABASE_URL'") == "KeyError:DATABASE_URL"


def test_signature_falls_back_to_the_file_then_the_message():
    assert signature_from_exception("SyntaxError", "invalid syntax", last_file="/app/items.py") == "SyntaxError:items.py"
    assert signature_from_exception("RuntimeError", "boom 42 times") == "RuntimeError:boom # times"


# --- the bad-start timeline from the grilling ------------------------------

def test_one_planted_bug_gives_exactly_four_events_with_one_signature():
    det, events, clock = make_detector()
    det.on_start()  # first start, not a restart

    for _ in range(3):  # crash, restart, crash, restart, crash, restart
        crash_once(det, clock)
    det.on_http("/healthz", status=None, error="refused")
    det.on_http("/", status=None, error="refused")
    det.on_http("/healthz", status=None, error="refused")

    assert [e.kind for e in events] == ["log_pattern", "exit", "restart_loop", "http"]
    assert {e.signature for e in events} == {"ModuleNotFoundError:requests"}
    assert all(e.level == "crash" for e in events)


def test_every_event_carries_the_log_excerpt_and_exit_code():
    det, events, clock = make_detector()
    crash_once(det, clock)

    exit_event = next(e for e in events if e.kind == "exit")
    assert exit_event.exit_code == 1
    assert exit_event.log_excerpt[-1] == "ModuleNotFoundError: No module named 'requests'"


def test_same_bug_reports_again_after_the_dedup_window():
    det, events, clock = make_detector()
    crash_once(det, clock)
    clock.advance(DEFAULTS["observer"]["dedup_window_s"] + 1)
    crash_once(det, clock)

    assert [e.kind for e in events] == ["log_pattern", "exit", "log_pattern", "exit"]


def test_a_different_bug_is_a_new_problem():
    det, events, clock = make_detector()
    crash_once(det, clock)
    det.on_log_line("KeyError: 'DATABASE_URL'")

    assert events[-1].signature == "KeyError:DATABASE_URL"
    assert len(events) == 3


# --- fallbacks and levels --------------------------------------------------

def test_exit_without_any_error_line_gets_a_fallback_signature():
    det, events, _ = make_detector()
    det.on_exit(137)

    assert events[0].signature == "exit:137"


def test_clean_exit_is_not_a_crash():
    det, events, _ = make_detector()
    det.on_exit(0)

    assert events == []


def test_http_5xx_and_timeout_are_crashes_after_two_in_a_row():
    det, events, _ = make_detector()
    for _ in range(2):
        det.on_http("/healthz", status=503, error=None)
        det.on_http("/", status=None, error="timeout")

    assert [(e.level, e.signature) for e in events] == [
        ("crash", "http:503:/healthz"),
        ("crash", "http:timeout"),
    ]


def test_one_refused_probe_while_booting_is_not_a_crash():
    det, events, _ = make_detector()
    det.on_http("/healthz", status=None, error="refused")
    det.on_http("/healthz", status=200, error=None)   # booted: the counter resets
    det.on_http("/healthz", status=None, error="refused")

    assert events == []


def test_refused_on_every_url_is_one_event():
    det, events, _ = make_detector()
    for _ in range(2):
        for path in ("/", "/healthz", "/api/items"):
            det.on_http(path, status=None, error="refused")

    assert [e.signature for e in events] == ["http:refused"]


def test_404_is_a_suggestion_with_the_long_window():
    det, events, clock = make_detector()
    det.on_http("/api/items", status=404, error=None)
    clock.advance(DEFAULTS["observer"]["dedup_window_s"] + 1)  # past the crash window...
    det.on_http("/api/items", status=404, error=None)           # ...but inside the suggestion window

    assert len(events) == 1
    assert events[0].level == "suggestion"
    assert events[0].signature == "http:404:/api/items"


def test_2xx_is_silent():
    det, events, _ = make_detector()
    det.on_http("/healthz", status=200, error=None)

    assert events == []


def test_a_non_matching_log_line_is_silent():
    det, events, _ = make_detector()
    det.on_log_line('INFO: 172.22.0.2 - "GET /healthz HTTP/1.1" 200 OK')

    assert events == []


def test_restart_counts_even_when_the_exit_event_comes_after_the_start():
    det, events, clock = make_detector()
    det.on_start()
    for _ in range(3):
        for line in IMPORT_TRACEBACK:
            det.on_log_line(line)
        det.on_die(1)          # Docker "die", handled at once
        det.on_start()         # Docker restarts within the 1 s exit delay...
        det.on_exit(1)         # ...so the delayed exit event lands after the start
        clock.advance(1)

    assert "restart_loop" in [e.kind for e in events]


def test_two_restarts_are_not_a_loop_yet():
    det, events, clock = make_detector()
    det.on_start()
    crash_once(det, clock)
    crash_once(det, clock)

    assert "restart_loop" not in [e.kind for e in events]


# --- P3 heals: heal_restart() ----------------------------------------------

def crash_with_500(det):
    for line in IMPORT_TRACEBACK[:2] + ["ValueError: bad price"]:
        det.on_log_line(line)
    for _ in range(2):
        det.on_http("/", status=500, error=None)


def test_a_failed_heal_is_reported_even_inside_the_dedup_window():
    det, events, clock = make_detector()
    crash_with_500(det)
    before = [(e.kind, e.signature) for e in events]

    clock.advance(20)                 # well inside the 60 s dedup window
    det.heal_restart()
    det.on_die(0)
    det.on_start()
    crash_with_500(det)               # the patch did not work: same bug again

    assert [(e.kind, e.signature) for e in events] == before * 2


def test_a_good_heal_is_silent_while_the_target_boots():
    det, events, clock = make_detector()
    for _ in range(30):               # down for 90 s while the LLM writes the patch
        det.on_http("/", status=None, error="refused")
        clock.advance(3)
    events.clear()

    det.heal_restart()
    det.on_start()
    det.on_http("/", status=None, error="refused")   # still booting
    det.on_http("/", status=200, error=None)

    assert events == []


def test_any_start_resets_the_failed_probe_count():
    det, events, clock = make_detector()
    det.on_http("/", status=None, error="refused")
    det.on_start()                    # not a heal, e.g. make unbug
    det.on_http("/", status=None, error="refused")

    assert events == []


def test_late_news_about_the_old_code_is_ignored_after_a_heal():
    det, events, clock = make_detector()
    old = clock()
    det.on_die(1)
    clock.advance(0.2)
    det.heal_restart()
    det.on_log_line("ValueError: still the old code")          # before the start: ignored
    clock.advance(0.5)
    det.on_start(at=clock())
    for line in IMPORT_TRACEBACK:                              # written before, delivered after
        det.on_log_line(line, at=old)
    det.on_exit(1, at=old)

    assert events == []

    det.on_log_line("ValueError: new code", at=clock() + 0.1)  # the new code is watched normally
    assert [e.signature for e in events] == ["ValueError:new code"]


def test_a_start_from_before_the_heal_does_not_end_the_wait():
    det, events, clock = make_detector()
    before = clock()
    clock.advance(0.1)
    det.heal_restart()
    det.on_start(at=before)           # Docker's own restart of the old code, delivered late
    det.on_exit(1)

    assert events == []


def test_reporting_resumes_if_the_heal_restart_never_happens():
    det, events, clock = make_detector()
    det.heal_restart()
    clock.advance(DEFAULTS["observer"]["heal_restart_timeout_s"])
    det.on_exit(1)

    assert [e.signature for e in events] == ["exit:1"]


def test_a_heal_does_not_repeat_suggestions():
    det, events, clock = make_detector()
    det.on_http("/api/items", status=404, error=None)
    det.heal_restart()
    det.on_start()
    det.on_http("/api/items", status=404, error=None)

    assert len(events) == 1
