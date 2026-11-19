"""Structured, metadata-only application logging."""
import json
import logging
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, object] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        for name in ("request_id", "method", "status_code", "latency_ms"):
            value = getattr(record, name, None)
            if value is not None:
                entry[name] = value
        return json.dumps(entry)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("shopease")
    logger.handlers = [handler]
    logger.setLevel(level)
    logger.propagate = False
