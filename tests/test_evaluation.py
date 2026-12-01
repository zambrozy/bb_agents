"""Tests for scoring auctions against par and the evaluation stats."""

import math

import pytest

from consts.bidding import Strain
from consts.cards import Seat, Vulnerability
from consts.train import RewardName
from models.bidding import ContractResult
from models.sampler import DealAnalysis
from models.train import RewardConfig
from sampler import DealSampler
from train import bootstrap_ci, evaluate_auction, mean_se
from train import paired_difference
from train.evaluation import history_from_calls, slam_makeable

DEAL = DealSampler(seed=1).sample_deal()
REWARDS = {
    "imp": RewardConfig(name=RewardName.IMP),
    "tanh": RewardConfig(name=RewardName.TANH),
}


def _analysis(tricks: int, par_score: list[str]) -> DealAnalysis:
    """Analysis where every seat takes `tricks` in every strain
    (int, par_score as DDS gives it) -> DealAnalysis."""
    return DealAnalysis(
        tricks={s: {seat: tricks for seat in Seat} for s in Strain},
        par_score=par_score,
        par_contracts=[],
    )


def test_par_for_dealer_side():
    """Par comes from the view of the side bidding first."""
    analysis = _analysis(7, ["NS 130", "EW 120"])
    assert analysis.par_for(Seat.NORTH) == 130
    assert analysis.par_for(Seat.SOUTH) == 130
    assert analysis.par_for(Seat.EAST) == -120
    assert analysis.par_for(Seat.WEST) == -120


def test_slam_makeable():
    """12 tricks somewhere make a slam makeable, 11 do not."""
    assert slam_makeable(_analysis(12, ["NS 0", "EW 0"]))
    assert not slam_makeable(_analysis(11, ["NS 0", "EW 0"]))


def test_evaluation_matches_contract_result():
    """Score, par and rewards agree with ContractResult and g."""
    calls = ["1H", "P", "2H", "P", "P", "P"]
    analysis = DealSampler().analyze(DEAL, Vulnerability.NONE)
    evaluation = evaluate_auction(
        DEAL, Seat.NORTH, Vulnerability.NONE, calls, REWARDS, analysis
    )
    history = history_from_calls(Seat.NORTH, Vulnerability.NONE, calls)
    expected = ContractResult.from_history(history, analysis)
    assert evaluation.contract == "2H by NORTH"
    assert evaluation.level == 2
    assert evaluation.score_ns == expected.score_ns
    assert evaluation.vs_par == expected.vs_par
    assert evaluation.rewards["tanh"] == pytest.approx(
        math.tanh(expected.vs_par / 1000)
    )
    assert all(d <= 0 for d in evaluation.distances.values())


def test_passed_out_auction():
    """A passed-out deal scores 0, so it is -par off par."""
    evaluation = evaluate_auction(
        DEAL, Seat.EAST, Vulnerability.BOTH, ["P"] * 4, REWARDS
    )
    assert evaluation.contract is None
    assert evaluation.score_ns == 0
    assert evaluation.vs_par == -evaluation.par_ns
    assert not evaluation.slam_bid


def test_slam_flags():
    """A slam bid is flagged, made or not by its DD result."""
    analysis = _analysis(12, ["NS 980", "EW 980"])
    made = evaluate_auction(
        DEAL, Seat.NORTH, Vulnerability.NONE,
        ["6S", "P", "P", "P"], REWARDS, analysis,
    )
    assert made.slam_bid and made.slam_made and made.slam_makeable
    assert made.vs_par == 0
    failed = evaluate_auction(
        DEAL, Seat.NORTH, Vulnerability.NONE,
        ["7S", "P", "P", "P"], REWARDS, analysis,
    )
    assert failed.slam_bid and not failed.slam_made


def test_unfinished_auction_is_rejected():
    """Only finished auctions can be scored."""
    with pytest.raises(ValueError):
        evaluate_auction(
            DEAL, Seat.NORTH, Vulnerability.NONE, ["1H", "P"], REWARDS
        )


def test_mean_se():
    """Mean and s / sqrt(n); se is nan for one value."""
    mean, se = mean_se([1.0, 2.0, 3.0, 4.0])
    assert mean == 2.5
    assert se == pytest.approx(math.sqrt(5 / 3) / 2)
    assert math.isnan(mean_se([1.0])[1])


def test_bootstrap_ci_is_reproducible_and_brackets_mean():
    """The same seed gives the same interval around the mean."""
    values = [0.0, -0.1, -0.5, 0.0, -0.2, -0.05, 0.0, -0.3]
    low, high = bootstrap_ci(values, seed=3)
    assert (low, high) == bootstrap_ci(values, seed=3)
    assert low <= sum(values) / len(values) <= high


def test_paired_difference_uses_common_keys():
    """Only keys present in both count; the deal effect cancels."""
    a = {"d1": -0.1, "d2": -0.5, "d3": -0.2}
    b = {"d1": -0.2, "d2": -0.6, "d4": 0.0}
    mean, se, n = paired_difference(a, b)
    assert n == 2
    assert mean == pytest.approx(0.1)
    assert se == pytest.approx(0.0)
    with pytest.raises(ValueError):
        paired_difference({"x": 1.0}, {"y": 1.0})
