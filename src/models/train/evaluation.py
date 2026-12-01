"""Pydantic model of one auction scored against par."""

from pydantic import BaseModel

from consts.bidding import SMALL_SLAM_LEVEL


class AuctionEvaluation(BaseModel):
    """Final contract of an auction, played double dummy, compared
    to par and turned into rewards. All values from North-South's
    view.

    Attributes:
        contract (str | None): e.g. '4H X by NORTH'; None if passed
            out.
        level (int | None): Contract level; None if passed out.
        result (int | None): Double-dummy tricks minus tricks
            needed; >= 0 makes. None if passed out.
        score_ns (int): Score of the contract; 0 if passed out.
        par_ns (int): Par score, the dealer's side bidding first.
        vs_par (int): score_ns - par_ns.
        slam_makeable (bool): Whether some seat can take 12+ tricks
            in some strain (double dummy).
        rewards (dict[str, float]): Reward g(vs_par) per reward
            label.
    """

    contract: str | None = None
    level: int | None = None
    result: int | None = None
    score_ns: int
    par_ns: int
    vs_par: int
    slam_makeable: bool
    rewards: dict[str, float]

    @property
    def distances(self) -> dict[str, float]:
        """Distance from par -|g(vs_par)| per reward label
        (dict[str, float]); 0 is perfect, the same for both
        sides."""
        return {label: -abs(r) for label, r in self.rewards.items()}

    @property
    def slam_bid(self) -> bool:
        """Whether the final contract is a slam (bool)."""
        return self.level is not None and self.level >= SMALL_SLAM_LEVEL

    @property
    def slam_made(self) -> bool:
        """Whether a slam was bid and makes double dummy (bool)."""
        return self.slam_bid and self.result >= 0
