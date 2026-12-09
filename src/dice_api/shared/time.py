from datetime import UTC, datetime


def utcnow() -> datetime:
    """UTC timestamp truncated to seconds: API precision is seconds, not micros."""
    return datetime.now(UTC).replace(microsecond=0)
