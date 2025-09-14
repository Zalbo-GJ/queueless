from datetime import datetime


def key_for_join(joined_at: datetime) -> float:
    return joined_at.timestamp()


def key_between(before: float | None, after: float | None) -> float:
    if before is None and after is None:
        return 0.0
    if after is None:
        assert before is not None
        return before + 1.0
    if before is None:
        return after - 1.0
    return (before + after) / 2


def display_code(prefix: str, number: int) -> str:
    return f"{prefix}-{number:03d}"
