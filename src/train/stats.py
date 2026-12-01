"""Means with uncertainty for evaluation results (one value per
deal)."""

import math
import random
import statistics

from consts.train import BOOTSTRAP_LEVEL, BOOTSTRAP_RESAMPLES


def mean_se(values: list[float]) -> tuple[float, float]:
    """Mean and its standard error s / sqrt(n) (list[float])
    -> (mean, se); se is nan for fewer than 2 values.

    Raises:
        ValueError: If `values` is empty.
    """
    mean = statistics.fmean(values)
    if len(values) < 2:
        return mean, math.nan
    return mean, statistics.stdev(values) / math.sqrt(len(values))


def bootstrap_ci(
    values: list[float],
    resamples: int = BOOTSTRAP_RESAMPLES,
    level: float = BOOTSTRAP_LEVEL,
    seed: int | None = None,
) -> tuple[float, float]:
    """Percentile bootstrap interval of the mean (values, resamples,
    level in (0, 1), seed) -> (low, high).

    Resamples the values with replacement and recomputes the mean;
    no new data is needed.
    """
    rng = random.Random(seed)
    n = len(values)
    means = sorted(
        statistics.fmean(rng.choices(values, k=n))
        for _ in range(resamples)
    )
    tail = (1 - level) / 2
    low = means[int(tail * (resamples - 1))]
    high = means[int((1 - tail) * (resamples - 1))]
    return low, high


def paired_difference(
    a: dict[str, float], b: dict[str, float]
) -> tuple[float, float, int]:
    """Mean difference a - b over the keys (e.g. deals) both have
    (a, b: key -> value) -> (mean, se, n).

    Pairing removes how hard each deal is, so the se is much smaller
    than for unpaired means.

    Raises:
        ValueError: If a and b share no keys.
    """
    common = sorted(a.keys() & b.keys())
    if not common:
        raise ValueError("no common keys to pair")
    mean, se = mean_se([a[key] - b[key] for key in common])
    return mean, se, len(common)
