"""The event format: what the Observer publishes and what P2 / P3 receive. See p1/CONTRACT.md."""

import itertools
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Literal, Optional

Level = Literal["crash", "suggestion"]
Kind = Literal["exit", "log_pattern", "restart_loop", "http"]

_seq = itertools.count(1)


@dataclass
class Event:
    level: Level                       # crash = heal it; suggestion = show it, never patch it
    kind: Kind                         # HOW the problem showed up
    signature: str                     # WHAT the problem is, e.g. "ModuleNotFoundError:requests"
    detail: str                        # one human-readable line for the dashboard
    ts: float                          # unix time, seconds
    exit_code: Optional[int] = None
    http_status: Optional[int] = None
    url: Optional[str] = None
    log_excerpt: list[str] = field(default_factory=list)
    id: str = ""

    def __post_init__(self):
        if not self.id:
            self.id = f"{self.level}-{int(self.ts * 1000)}-{next(_seq)}"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["time"] = datetime.fromtimestamp(self.ts, timezone.utc).isoformat(timespec="seconds")
        return d
