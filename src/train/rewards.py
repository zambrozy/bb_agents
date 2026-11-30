"""Zero-sum rewards g(score - par) of a finished auction.

Every g is odd (g(-x) = -g(x)) and increasing, so the reward of
East-West is exactly minus the reward of North-South. The input
`vs_par` is `ContractResult.vs_par`: NS score minus NS par.
"""

import math
from bisect import bisect_right
from collections.abc import Callable
from functools import partial

from consts.cards import Seat
from consts.train import (
    IMP_BOUNDS,
    LINEAR_SCALE,
    MAX_IMPS,
    POWER_CLIP,
    POWER_EXPONENT,
    POWER_SCALE,
    TANH_SCALE,
    RewardName,
)
from models.train import RewardConfig


def imps(points: int) -> int:
    """IMPs of a swing of `points` (int) -> int in -24..24,
    signed like `points`."""
    value = bisect_right(IMP_BOUNDS, abs(points))
    return value if points >= 0 else -value


def imp_reward(vs_par: int) -> float:
    """IMPs against par divided by 24 (int) -> float in [-1, 1]."""
    return imps(vs_par) / MAX_IMPS


def linear_reward(vs_par: int, scale: float = LINEAR_SCALE) -> float:
    """Plain points against par, x / s (int, float) -> float;
    unbounded."""
    return vs_par / scale


def tanh_reward(vs_par: int, scale: float = TANH_SCALE) -> float:
    """tanh(x / s) (int, float) -> float in (-1, 1)."""
    return math.tanh(vs_par / scale)


def power_reward(
    vs_par: int,
    scale: float = POWER_SCALE,
    power: float = POWER_EXPONENT,
    clip: float | None = POWER_CLIP,
) -> float:
    """sign(x) |x / s| ** p clipped to [-clip, clip]
    (int, float, float, float | None) -> float.

    p > 1 weights big swings more, p < 1 weights them less and
    p = 1 is linear. clip=None leaves the reward unbounded.
    """
    value = math.copysign(abs(vs_par / scale) ** power, vs_par)
    if clip is None:
        return value
    return max(-clip, min(clip, value))


# Reward shape -> its function g(vs_par, **params) -> float.
REWARDS: dict[RewardName, Callable[..., float]] = {
    RewardName.IMP: imp_reward,
    RewardName.LINEAR: linear_reward,
    RewardName.TANH: tanh_reward,
    RewardName.POWER: power_reward,
}


def make_reward(config: RewardConfig) -> Callable[[int], float]:
    """NS reward function of a config (RewardConfig)
    -> Callable[[int], float] mapping vs_par to the reward."""
    return partial(REWARDS[config.name], **config.params())


def seat_reward(reward_ns: float, seat: Seat) -> float:
    """Reward of `seat`'s side from the NS reward (float, Seat)
    -> float; negated for East-West."""
    return reward_ns if seat.is_same_side(Seat.NORTH) else -reward_ns
