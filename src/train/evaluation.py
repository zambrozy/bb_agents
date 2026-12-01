"""Score a finished auction against par with the training rewards."""

from consts.bidding import BOOK_TRICKS, SMALL_SLAM_LEVEL
from consts.cards import Seat, Vulnerability
from models.bidding import BiddingHistory, Call, ContractResult
from models.cards import Deal
from models.sampler import DealAnalysis
from models.train import AuctionEvaluation, RewardConfig
from sampler import DealSampler
from train.rewards import make_reward


def history_from_calls(
    dealer: Seat, vulnerability: Vulnerability, calls: list[str]
) -> BiddingHistory:
    """Replay calls into a history (Seat, Vulnerability, calls such
    as ['1H', 'P']) -> BiddingHistory.

    Raises:
        ValueError: If a call does not parse or is illegal.
    """
    history = BiddingHistory(dealer=dealer, vulnerability=vulnerability)
    for text in calls:
        history.add(Call.from_str(text))
    return history


def slam_makeable(analysis: DealAnalysis) -> bool:
    """Whether some seat takes 12+ tricks in some strain double
    dummy (DealAnalysis) -> bool."""
    needed = SMALL_SLAM_LEVEL + BOOK_TRICKS
    return any(
        tricks >= needed
        for by_seat in analysis.tricks.values()
        for tricks in by_seat.values()
    )


def evaluate_auction(
    deal: Deal,
    dealer: Seat,
    vulnerability: Vulnerability,
    calls: list[str],
    rewards: dict[str, RewardConfig],
    analysis: DealAnalysis | None = None,
) -> AuctionEvaluation:
    """Score a finished auction against par (deal, dealer,
    vulnerability, calls in order, rewards: label -> RewardConfig,
    analysis: DDS analysis of the deal at this vulnerability, or
    None to compute it) -> AuctionEvaluation.

    Raises:
        ValueError: If a call is illegal or the auction is not over.
    """
    history = history_from_calls(dealer, vulnerability, calls)
    if not history.is_over:
        raise ValueError(f"auction not finished: {calls}")
    if analysis is None:
        analysis = DealSampler().analyze(deal, vulnerability)
    result = ContractResult.from_history(history, analysis)
    contract = history.contract
    return AuctionEvaluation(
        contract=result.contract,
        level=contract.level if contract else None,
        result=result.result,
        score_ns=result.score_ns,
        par_ns=result.par_ns,
        vs_par=result.vs_par,
        slam_makeable=slam_makeable(analysis),
        rewards={
            label: make_reward(config)(result.vs_par)
            for label, config in rewards.items()
        },
    )
