"""Tests for the zero-sum training rewards g(score - par)."""

import math

import pytest
from pydantic import ValidationError

from consts.cards import Seat
from consts.train import RewardName
from models.train import RewardConfig
from train import REWARDS, make_reward, seat_reward
from train.rewards import imps, power_reward

# Swings against par seen in practice, up to a 7NTxx disaster.
SWINGS = [0, 10, 20, 50, 130, 420, 500, 620, 1000, 1430, 2210, 7600]
CONFIGS = [
    RewardConfig(name=RewardName.IMP),
    RewardConfig(name=RewardName.LINEAR),
    RewardConfig(name=RewardName.TANH),
    RewardConfig(name=RewardName.POWER),
    RewardConfig(name=RewardName.POWER, power=1 / 3, clip=None),
]


def test_every_shape_is_registered():
    """REWARDS has a function for each RewardName."""
    assert set(REWARDS) == set(RewardName)


@pytest.mark.parametrize(
    ("points", "expected"),
    [(0, 0), (10, 0), (20, 1), (420, 9), (430, 10), (1000, 14),
     (1430, 16), (4000, 24), (7600, 24), (-420, -9)],
)
def test_imp_table(points, expected):
    """IMP checkpoints of the WBF scale, signed like the swing."""
    assert imps(points) == expected


@pytest.mark.parametrize("config", CONFIGS, ids=str)
def test_reward_is_odd(config):
    """g(-x) = -g(x): the reward is zero-sum."""
    g = make_reward(config)
    for x in SWINGS:
        assert g(-x) == pytest.approx(-g(x))


@pytest.mark.parametrize("config", CONFIGS, ids=str)
def test_reward_is_monotonic(config):
    """A better result never gets a smaller reward."""
    g = make_reward(config)
    xs = sorted({s * sign for s in SWINGS for sign in (1, -1)})
    values = [g(x) for x in xs]
    assert values == sorted(values)


@pytest.mark.parametrize(
    "name", [RewardName.IMP, RewardName.TANH, RewardName.POWER]
)
def test_bounded_rewards_stay_in_unit_interval(name):
    """IMP, tanh and clipped power rewards lie in [-1, 1]."""
    g = make_reward(RewardConfig(name=name))
    assert all(-1 <= g(x) <= 1 for x in SWINGS + [-s for s in SWINGS])


def test_power_reward_shape():
    """The power reward is sign(x) |x / s| ** p before clipping."""
    assert power_reward(500, scale=1000, power=3) == pytest.approx(0.125)
    assert power_reward(-8000, scale=1000, power=3) == -1.0
    root = power_reward(8000, scale=1000, power=1 / 3, clip=None)
    assert root == pytest.approx(2.0)


def test_config_overrides_defaults():
    """Parameters set in the config reach the reward function."""
    g = make_reward(RewardConfig(name=RewardName.TANH, scale=500))
    assert g(500) == pytest.approx(math.tanh(1))


def test_config_rejects_foreign_params():
    """A parameter the shape does not take is a validation error."""
    with pytest.raises(ValidationError):
        RewardConfig(name=RewardName.IMP, scale=1000)
    with pytest.raises(ValidationError):
        RewardConfig(name=RewardName.TANH, power=3)


def test_seat_reward_negates_for_east_west():
    """NS seats get the NS reward, EW seats its negation."""
    assert seat_reward(0.5, Seat.NORTH) == 0.5
    assert seat_reward(0.5, Seat.SOUTH) == 0.5
    assert seat_reward(0.5, Seat.EAST) == -0.5
    assert seat_reward(0.5, Seat.WEST) == -0.5
