import math

import pytest

from tools.performance_audit import stats, timed


def test_nearest_rank_and_median():
    values = list(range(20, 0, -1))
    result = stats(values)
    assert result["n"] == 20 and result["p50_ms"] == 10.5
    assert result["p95_ms"] == 19 and result["max_ms"] == 20
    assert result["samples_ms"][0] == 20
    assert stats([1, 3, 2])["p95_ms"] == 3


@pytest.mark.parametrize("bad", [[], [math.nan], [-1], [math.inf]])
def test_invalid_samples(bad):
    with pytest.raises(ValueError):
        stats(bad)


def test_timing_does_not_hide_errors():
    assert timed(sum, [1, 3])[0] == 4
    with pytest.raises(ZeroDivisionError):
        timed(lambda: 1 / 0)
