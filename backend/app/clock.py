from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from app.models import Business


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class FixedClock:
    def __init__(self, start: datetime) -> None:
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)


class ScaledClock:
    """Simulated time: sim_anchor + (base.now() - real_anchor) * scale."""

    def __init__(
        self, base: Clock, real_anchor: datetime, sim_anchor: datetime, scale: float
    ) -> None:
        self.base = base
        self.real_anchor = real_anchor
        self.sim_anchor = sim_anchor
        self.scale = scale

    def now(self) -> datetime:
        return self.sim_anchor + (self.base.now() - self.real_anchor) * self.scale


def _check(scale: Any, real_anchor: datetime, sim_anchor: datetime) -> float:
    if isinstance(scale, bool) or not isinstance(scale, int | float) or not scale > 0:
        raise ValueError("sim scale must be a positive number")
    for anchor in (real_anchor, sim_anchor):
        if anchor.tzinfo is None or anchor.utcoffset() is None:
            raise ValueError("sim anchors must be timezone-aware")
    return float(scale)


def sim_settings(scale: float, real_anchor: datetime, sim_anchor: datetime) -> dict[str, Any]:
    """The initial settings["sim"] of a sandbox business (simulation not running)."""
    _check(scale, real_anchor, sim_anchor)
    return {
        "scale": scale,
        "real_anchor": real_anchor.isoformat(),
        "sim_anchor": sim_anchor.isoformat(),
        "running": False,
        "generation": 0,
        "taken_over": [],
    }


def business_clock(base: Clock, biz: "Business") -> Clock:
    """The clock a business lives on: `base` unless it is a sandbox with settings["sim"].

    `base` must be the unscaled (real) clock; resolve once per entry point. A malformed
    settings["sim"] raises ValueError (cron loops isolate it per business).
    """
    if isinstance(base, ScaledClock):
        raise TypeError("business_clock needs the unscaled base clock")
    sim = (biz.settings or {}).get("sim")
    if sim is None:
        return base
    try:
        real_anchor = datetime.fromisoformat(sim["real_anchor"])
        sim_anchor = datetime.fromisoformat(sim["sim_anchor"])
        scale = sim["scale"]
    except (TypeError, KeyError) as exc:
        raise ValueError(f"malformed settings.sim: {exc!r}") from exc
    return ScaledClock(base, real_anchor, sim_anchor, _check(scale, real_anchor, sim_anchor))


def real_seconds(clock: Clock, sim_seconds: float) -> float:
    """Real seconds until `sim_seconds` of the clock's time have passed (arq defer_by)."""
    if isinstance(clock, ScaledClock):
        return sim_seconds / clock.scale
    return sim_seconds


_system_clock = SystemClock()


def get_clock() -> Clock:
    return _system_clock
