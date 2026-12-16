"""What the Observer knows about the target right now. Served by GET /api/status."""

import time
from dataclasses import asdict, dataclass, field
from typing import Optional


@dataclass
class TargetState:
    name: str
    docker_connected: bool = False
    state: str = "unknown"            # running | restarting | exited | missing | unknown
    exit_code: Optional[int] = None
    restart_count: int = 0            # Docker's own counter for this container
    image: Optional[str] = None
    started_at: Optional[str] = None
    http: dict = field(default_factory=dict)   # path -> {"status", "error", "ms", "ts"}
    updated: float = field(default_factory=time.time)

    def update_from_container(self, attrs: dict) -> None:
        """Copy the useful fields of `docker inspect` into the state."""
        st = attrs.get("State", {})
        self.state = st.get("Status", "unknown")
        self.exit_code = st.get("ExitCode")
        self.started_at = st.get("StartedAt")
        self.restart_count = attrs.get("RestartCount", 0)
        self.image = attrs.get("Config", {}).get("Image")
        self.updated = time.time()

    def mark_missing(self) -> None:
        self.state, self.exit_code, self.updated = "missing", None, time.time()

    def to_dict(self) -> dict:
        return asdict(self)
