"""Constants of RL training: reward functions and their defaults."""

from enum import StrEnum


class RewardName(StrEnum):
    """Shape g of the reward g(score - par) for North-South."""

    IMP = "imp"
    LINEAR = "linear"
    TANH = "tanh"
    POWER = "power"


# Lower bound (in points) of each IMP step: a swing of at least
# IMP_BOUNDS[i] points is worth i + 1 IMPs (WBF scale, 0..24).
IMP_BOUNDS = (
    20, 50, 90, 130, 170, 220, 270, 320, 370, 430, 500, 600,
    750, 900, 1100, 1300, 1500, 1750, 2000, 2250, 2500, 3000,
    3500, 4000,
)
# Largest IMP value; the IMP reward is divided by it into [-1, 1].
MAX_IMPS = len(IMP_BOUNDS)

# Default point scale s inside g(x / s) per reward shape.
LINEAR_SCALE = 1000.0
TANH_SCALE = 1000.0
POWER_SCALE = 1000.0

# Default exponent p of the power reward sign(x) |x / s| ** p.
POWER_EXPONENT = 3.0
# Default bound of the power reward: clipped to [-clip, clip].
POWER_CLIP = 1.0

# Bootstrap of a mean: resamples and confidence level.
BOOTSTRAP_RESAMPLES = 1000
BOOTSTRAP_LEVEL = 0.95

# Reward shape -> parameters its function accepts besides vs_par.
REWARD_PARAMS = {
    RewardName.IMP: frozenset(),
    RewardName.LINEAR: frozenset({"scale"}),
    RewardName.TANH: frozenset({"scale"}),
    RewardName.POWER: frozenset({"scale", "power", "clip"}),
}
