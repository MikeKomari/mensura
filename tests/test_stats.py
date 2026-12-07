import numpy as np
import pytest

from mensura.stats import paired_bootstrap


def test_interval_covers_known_difference_about_95_percent_of_the_time() -> None:
    true_diff = 0.10
    trials, covered = 200, 0
    for seed in range(trials):
        rng = np.random.default_rng(seed)
        d = rng.normal(true_diff, 0.2, size=60)
        result = paired_bootstrap(d, resamples=2_000, seed=seed)
        covered += result.interval.low <= true_diff <= result.interval.high
    coverage = covered / trials
    assert 0.90 <= coverage <= 0.99, coverage


def test_interval_detects_clear_difference_and_contains_mean() -> None:
    rng = np.random.default_rng(7)
    d = rng.normal(-0.2, 0.1, size=50)
    result = paired_bootstrap(d, seed=1)
    assert result.interval.low <= result.interval.mean <= result.interval.high
    assert result.interval.high < 0
    assert result.minimum_detectable_change == pytest.approx(2.8 * result.standard_error)


def test_same_inputs_same_interval() -> None:
    d = np.random.default_rng(3).normal(0, 0.1, size=40)
    assert paired_bootstrap(d, seed=5) == paired_bootstrap(d, seed=5)


def test_all_equal_differences_collapse() -> None:
    result = paired_bootstrap([0.0] * 30)
    assert (result.interval.low, result.interval.high) == (0.0, 0.0)
    assert result.method.startswith("degenerate")


def test_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        paired_bootstrap([])
    with pytest.raises(ValueError):
        paired_bootstrap([0.1, float("nan")])
