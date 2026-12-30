from enum import IntEnum


class BidStrain(IntEnum):
    """Card suit, ordered for bidding purposes."""

    NOTRUMP = 4
    SPADES = 3
    HEARTS = 2
    DIAMONDS = 1
    CLUBS = 0

#pass, double and redouble tokens
class BidNoStrain(IntEnum):
    """Tokens for bids which does not include strain"""
    PASS = 0
    DOUBLE = 1
    REDOUBLE = 2

# Number of calls = size of the policy output (P, X, XX + 35 bids).
N_CALLS = 38

#PAD and BOS tokens
PAD = 38
BOS = 39

#admissible call detokenizer type
STRING = 'string'
CALL = 'call'

class PlayerLabels(IntEnum):
    """Labels for a seat relative players"""

    ME = 0
    LHO = 1
    PARTNER = 2
    RHO = 3 
