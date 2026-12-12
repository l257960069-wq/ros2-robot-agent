"""Structured JSONL execution trace logger for Agent observability."""

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any


class TraceLogger:
    """Append structured task execution traces to a JSONL file."""

    def __init__(self, log_path: str | Path | None = None) -> None:
        if log_path is None:
            self.log_path = Path.cwd() / "logs" / "agent_traces.jsonl"
        else:
            self.log_path = Path(log_path)

    def log_trace(self, record: dict[str, Any]) -> dict[str, Any]:
        """Write one structured trace record with UTC timestamp."""
        enriched = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            **record,
        }
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(enriched, ensure_ascii=False) + "\n")
        return enriched
