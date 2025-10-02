from dataclasses import dataclass
from math import sqrt

MIN_SAMPLES = 5


@dataclass(frozen=True)
class ServiceStats:
    mean_s: float
    std_s: float


def update_ewma(
    mean: float | None,
    var: float | None,
    count: int,
    duration_s: float,
    alpha: float = 0.2,
) -> tuple[float, float, int]:
    if mean is None or var is None or count == 0:
        return (duration_s, 0.0, 1)
    diff = duration_s - mean
    new_mean = mean + alpha * diff
    new_var = (1 - alpha) * (var + alpha * diff**2)
    return (new_mean, new_var, count + 1)


def service_stats(
    default_duration_s: int, mean: float | None, var: float | None, count: int
) -> ServiceStats:
    if count < MIN_SAMPLES or mean is None or var is None:
        return ServiceStats(default_duration_s, 0.5 * default_duration_s)
    return ServiceStats(mean, sqrt(var))
