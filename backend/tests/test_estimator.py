import math

import pytest

from app.prediction.estimator import ServiceStats, service_stats, update_ewma


def test_update_ewma_first_and_second():
    assert update_ewma(None, None, 0, 600) == (600, 0.0, 1)
    m, v, n = update_ewma(600, 0.0, 1, 300)
    assert (m, n) == (540, 2) and v == pytest.approx(0.8 * 0.2 * 300**2)


def test_service_stats_uses_default_until_five():
    assert service_stats(600, 540.0, 100.0, 4) == ServiceStats(600, 300)
    assert service_stats(600, None, None, 0) == ServiceStats(600, 300)
    s = service_stats(600, 540.0, 144.0, 5)
    assert s.mean_s == 540.0 and s.std_s == pytest.approx(12.0)
    assert math.isclose(service_stats(600, 540.0, 144.0, 9).std_s, 12.0)
