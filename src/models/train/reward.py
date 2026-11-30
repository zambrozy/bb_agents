"""Pydantic model choosing the reward function of a training run."""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from consts.train import REWARD_PARAMS, RewardName


class RewardConfig(BaseModel):
    """Reward shape g and its parameters; None means the default.

    Attributes:
        name (RewardName): Shape g of the reward g(score - par).
        scale (float | None): Point scale s inside g(x / s).
        power (float | None): Exponent p of the power reward.
        clip (float | None): Bound of the power reward.
    """

    model_config = ConfigDict(frozen=True)

    name: RewardName
    scale: float | None = Field(default=None, gt=0)
    power: float | None = Field(default=None, gt=0)
    clip: float | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _check_params(self) -> Self:
        """Reject parameters the chosen shape does not take
        (-> RewardConfig); raises ValueError."""
        extra = set(self.params()) - REWARD_PARAMS[self.name]
        if extra:
            raise ValueError(
                f"reward '{self.name}' takes no {sorted(extra)}"
            )
        return self

    def params(self) -> dict[str, float]:
        """Parameters that were set, by name (-> dict[str, float])."""
        fields = {
            "scale": self.scale, "power": self.power, "clip": self.clip,
        }
        return {k: v for k, v in fields.items() if v is not None}
