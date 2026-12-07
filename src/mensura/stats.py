"""Paired bootstrap statistics (ADR 0001, ADR 0009)."""

from __future__ import annotations

import warnings
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict
from scipy import stats

# 95% confidence and 80% power: z(0.975) + z(0.80) = 1.960 + 0.842.
_MDE_FACTOR = 2.80

BootstrapMethod = Literal["percentile", "bca", "basic"]


def false_block_rate(tolerance: float, standard_error: float, confidence: float = 0.95) -> float:
    """Chance that a comparison of a version with itself blocks (ADR 0015).

    The gate blocks when ``mean - z * SE < -tolerance``. With no real change the mean is
    roughly normal around 0 with spread SE, so P(block) = Phi(z - tolerance / SE).
    """
    if standard_error <= 0:
        return 0.0
    z = float(stats.norm.ppf(0.5 + confidence / 2))
    return float(stats.norm.cdf(z - tolerance / standard_error))


def recommended_tolerance(
    standard_error: float, confidence: float = 0.95, max_false_block: float = 0.01
) -> float:
    """Tolerance whose normal-theory A/A false-block rate is ``max_false_block`` (ADR 0016).

    The default (1% in theory, about 4.3 x SE at 95% confidence) is deliberately conservative:
    on sparse, discrete LLM data the observed rate is higher than the normal theory predicts
    (see ``scripts/simulate_aa.py``).
    """
    z = float(stats.norm.ppf(0.5 + confidence / 2))
    return (z + float(stats.norm.ppf(1 - max_false_block))) * standard_error


class Interval(BaseModel):
    model_config = ConfigDict(frozen=True)

    mean: float
    low: float
    high: float
    confidence: float


class PairedResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    interval: Interval
    standard_error: float
    minimum_detectable_change: float
    n_cases: int
    method: str


def paired_bootstrap(
    differences: list[float] | np.ndarray,
    *,
    confidence: float = 0.95,
    resamples: int = 10_000,
    seed: int = 1234,
    method: BootstrapMethod = "percentile",
) -> PairedResult:
    """Interval for the mean per-case difference, resampling cases with replacement.

    Percentile by default (ADR 0015): BCa under-covers when only a few cases change between
    runs, which is the usual shape of LLM eval data. When every difference is identical the
    interval collapses to that value.
    """
    d = np.asarray(differences, dtype=float)
    if d.ndim != 1 or d.size == 0:
        raise ValueError("need at least one paired difference")
    if not np.all(np.isfinite(d)):
        raise ValueError("differences contain NaN or infinity")
    mean = float(d.mean())
    if d.size == 1 or np.ptp(d) == 0:
        return PairedResult(
            interval=Interval(mean=mean, low=mean, high=mean, confidence=confidence),
            standard_error=0.0,
            minimum_detectable_change=0.0,
            n_cases=int(d.size),
            method="degenerate (all differences equal)",
        )
    used: str = "BCa" if method == "bca" else method
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        result = stats.bootstrap(
            (d,),
            np.mean,
            n_resamples=resamples,
            confidence_level=confidence,
            method=method,
            vectorized=True,
            random_state=np.random.default_rng(seed),
        )
    low, high = float(result.confidence_interval.low), float(result.confidence_interval.high)
    if not (np.isfinite(low) and np.isfinite(high)):
        used = "percentile (fallback: interval undefined for this data)"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = stats.bootstrap(
                (d,),
                np.mean,
                n_resamples=resamples,
                confidence_level=confidence,
                method="percentile",
                vectorized=True,
                random_state=np.random.default_rng(seed),
            )
        low, high = float(result.confidence_interval.low), float(result.confidence_interval.high)
    se = float(result.standard_error)
    return PairedResult(
        interval=Interval(mean=mean, low=low, high=high, confidence=confidence),
        standard_error=se,
        minimum_detectable_change=_MDE_FACTOR * se,
        n_cases=int(d.size),
        method=used,
    )
