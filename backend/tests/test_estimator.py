import math

import pytest

from app.prediction.estimator import ServiceStats, service_stats, update_ewma


def test_update_ewma_first_and_second():
    assert update_ewma(None, None, 0, 600) == (600, 0.0, 1)
    m, v, n = update_ewma(600, 0.0, 1, 300)
    assert (m, n) == (540, 2) and v == pytest.approx(0.8 * 0.2 * 300**2)
