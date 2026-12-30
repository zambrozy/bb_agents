"""Tests for the auction tokenizer: calls, labels, hands and
vulnerability encodings."""

import pytest
import torch

from consts.cards import CARDS_PER_DEAL, CARDS_PER_SUIT, Seat
from consts.cards import Vulnerability
from consts.tokens import BOS, CALL, PAD, PlayerLabels
from models.bidding.call import Call
from models.cards import Deal
from sampler import DealSampler
from train.tokenizer import AuctionTokenizer

TOKENIZER = AuctionTokenizer()
DEAL = DealSampler(seed=1).sample_deal()
N_CALLS = PAD  # call tokens are 0 .. PAD - 1
KNOWN_HAND = {
    "N": "AKQJT98765432...",
    "E": ".AKQJT98765432..",
    "S": "..AKQJT98765432.",
    "W": "...AKQJT98765432",
}


# --- calls --------------------------------------------------------

@pytest.mark.parametrize(
    "call, token",
    [("P", 0), ("X", 1), ("XX", 2), ("1C", 3), ("1NT", 7),
     ("2C", 8), ("7NT", 37)],
)
def test_encode_call_ids(call, token):
    """Fixed ids: P, X, XX, then bids from 1C up to 7NT."""
    assert TOKENIZER.encode_call(call) == token
    assert TOKENIZER.encode_call(Call.from_str(call)) == token


def test_call_round_trip_all_tokens():
    """Every call token decodes and encodes back to itself, both
    through str and through Call."""
    for token in range(N_CALLS):
        text = TOKENIZER.decode_call(token)
        call = TOKENIZER.decode_call(token, call_output=CALL)
        assert isinstance(call, Call)
        assert TOKENIZER.encode_call(text) == token
        assert TOKENIZER.encode_call(call) == token


def test_bid_tokens_follow_bid_rank():
    """Bid tokens grow with Call.rank, so legality is `id > last`."""
    bids = [
        TOKENIZER.decode_call(token, call_output=CALL)
        for token in range(3, N_CALLS)
    ]
    ranks = [bid.rank for bid in bids]
    assert ranks == sorted(ranks)
    assert len(set(ranks)) == len(ranks)


@pytest.mark.parametrize("token", [PAD, BOS])
def test_decode_special_token_raises(token):
    """PAD and BOS are not calls."""
    with pytest.raises(ValueError):
        TOKENIZER.decode_call(token)


def test_decode_unknown_output_raises():
    """Only STRING and CALL outputs are accepted."""
    with pytest.raises(ValueError):
        TOKENIZER.decode_call(0, call_output="json")


# --- auctions -----------------------------------------------------

def test_encode_empty_auction_is_long():
    """The dealer's first turn has no history; still a long tensor."""
    encoded = TOKENIZER.encode_bid_seq([])
    assert encoded.dtype == torch.long
    assert encoded.shape == (0,)


def test_encode_bid_seqs_pads_right():
    """Shorter auctions are right-padded with PAD."""
    encoded = TOKENIZER.encode_bid_seqs_ls([["1C", "P", "1H"], ["P"]])
    assert encoded.tolist() == [[3, 0, 5], [0, PAD, PAD]]
    assert encoded.dtype == torch.long


def test_auction_batch_round_trip():
    """Decoding a padded batch gives the auctions back, PAD dropped."""
    auctions = [["1C", "P", "1H", "X", "XX"], ["P"], ["7NT"]]
    encoded = TOKENIZER.encode_bid_seqs_ls(auctions)
    assert TOKENIZER.decode_bid_seqs_batch(encoded) == auctions
    calls = TOKENIZER.decode_bid_seqs_batch(encoded, call_output=CALL)
    assert [[str(c) for c in row] for row in calls] == auctions


# --- player labels ------------------------------------------------

def test_labels_padded_batch():
    """Labels use each row's real length; last call is always RHO
    and PAD positions keep PAD."""
    encoded = TOKENIZER.encode_bid_seqs_ls(
        [["1C", "P", "1H"], ["P"], ["P", "P", "P", "1S", "X"]]
    )
    me, lho, partner, rho = (int(label) for label in PlayerLabels)
    labels, lengths = TOKENIZER.label_players_calls(encoded)
    assert labels.tolist() == [
        [lho, partner, rho, PAD, PAD],
        [rho, PAD, PAD, PAD, PAD],
        [rho, me, lho, partner, rho],
    ]
    assert lengths.tolist() == [3, 1, 5]


def test_labels_single_sequence():
    """A 1-D auction gets 1-D labels and a scalar length."""
    encoded = TOKENIZER.encode_bid_seq(["1C", "P"])
    labels, length = TOKENIZER.label_players_calls(encoded)
    assert labels.tolist() == [PlayerLabels.PARTNER, PlayerLabels.RHO]
    assert length.item() == 2


def test_labels_empty_sequence():
    """No calls -> no labels, length 0."""
    labels, length = TOKENIZER.label_players_calls(
        TOKENIZER.encode_bid_seq([])
    )
    assert labels.shape == (0,)
    assert length.item() == 0


# --- hands --------------------------------------------------------

def test_deal_multi_hot_shape_and_counts():
    """Each seat holds 13 cards and each card belongs to one seat."""
    encoding = TOKENIZER.deals_multi_hot_encoding(DEAL)
    assert encoding.shape == (len(Seat), CARDS_PER_DEAL)
    assert encoding.sum(dim=1).tolist() == [CARDS_PER_SUIT] * len(Seat)
    assert encoding.sum(dim=0).tolist() == [1] * CARDS_PER_DEAL


def test_deal_multi_hot_card_ids():
    """Card id = 13 * suit + rank - 2: North holds all spades
    (ids 0..12), East all hearts (13..25) and so on."""
    encoding = TOKENIZER.deals_multi_hot_encoding(KNOWN_HAND)
    for seat in Seat:
        start = seat.value * CARDS_PER_SUIT
        expected = torch.zeros(CARDS_PER_DEAL)
        expected[start:start + CARDS_PER_SUIT] = 1
        assert torch.equal(encoding[seat], expected)


def test_deal_dict_and_model_match():
    """A deal dict and the Deal model encode the same."""
    deal = Deal.from_dict(KNOWN_HAND)
    assert torch.equal(
        TOKENIZER.deals_multi_hot_encoding(deal),
        TOKENIZER.deals_multi_hot_encoding(KNOWN_HAND),
    )


def test_deals_batch_matches_single():
    """A batch stacks the single-deal encodings."""
    other = DealSampler(seed=2).sample_deal()
    batch = TOKENIZER.deals_multi_hot_encoding([DEAL, other])
    assert batch.shape == (2, len(Seat), CARDS_PER_DEAL)
    assert torch.equal(batch[0], TOKENIZER.deals_multi_hot_encoding(DEAL))
    assert torch.equal(
        batch[1], TOKENIZER.deals_multi_hot_encoding(other)
    )


# --- vulnerability ------------------------------------------------

@pytest.mark.parametrize(
    "vuln, expected",
    [(Vulnerability.NONE, [0, 0, 0, 0]),
     (Vulnerability.BOTH, [1, 1, 1, 1]),
     (Vulnerability.NS, [2, 3, 2, 3]),
     (Vulnerability.EW, [3, 2, 3, 2])],
)
def test_vuln_encoding_per_seat(vuln, expected):
    """Relative vulnerability by seat; enum, name and int agree."""
    for value in (vuln, vuln.name, vuln.value):
        encoded = TOKENIZER.batch_vuln_encoding(value)
        assert encoded.tolist() == expected


def test_vuln_encoding_matches_is_vulnerable():
    """'We vulnerable' labels agree with Vulnerability.is_vulnerable."""
    for vuln in Vulnerability:
        encoded = TOKENIZER.batch_vuln_encoding(vuln).tolist()
        for seat in Seat:
            we = vuln.is_vulnerable(seat)
            they = vuln.is_vulnerable(Seat((seat + 1) % len(Seat)))
            assert (encoded[seat] in (1, 2)) == we
            assert (encoded[seat] in (1, 3)) == they


def test_vuln_encoding_batch():
    """A list gives one row per vulnerability."""
    encoded = TOKENIZER.batch_vuln_encoding(["NONE", "EW"])
    assert encoded.tolist() == [[0, 0, 0, 0], [3, 2, 3, 2]]


# --- whole auctions -----------------------------------------------

def test_encode_auction_ls_shapes():
    """Recorded auctions encode to batch tensors of matching size."""
    records = [
        {"deal": KNOWN_HAND, "dealer": "NORTH",
         "vulnerability": "NS", "auction": ["1C", "P", "P", "P"]},
        {"deal": DEAL.to_dict(), "dealer": "WEST",
         "vulnerability": "NONE", "auction": ["P", "P", "P", "P"]},
    ]
    deals, dealers, vulns, auctions = TOKENIZER.encode_auction_ls(records)
    assert deals.shape == (2, len(Seat), CARDS_PER_DEAL)
    assert dealers.tolist() == [Seat.NORTH, Seat.WEST]
    assert vulns.tolist() == [[2, 3, 2, 3], [0, 0, 0, 0]]
    assert auctions.tolist() == [[3, 0, 0, 0], [0, 0, 0, 0]]


# --- player-to-act view -------------------------------------------

def _seat_suit(seat: Seat) -> torch.Tensor:
    """Multi-hot hand of `seat` in KNOWN_HAND, which holds the whole
    suit number `seat` (Seat) -> (52,) tensor."""
    expected = torch.zeros(CARDS_PER_DEAL)
    start = seat.value * CARDS_PER_SUIT
    expected[start:start + CARDS_PER_SUIT] = 1
    return expected


def _turn_view(dealer: str, vulnerability: str, auction: list[str]):
    """Player-to-act view of one KNOWN_HAND auction (str, str,
    list[str]) -> tuple of tensors from encode_batch_bid_turn."""
    record = {"deal": KNOWN_HAND, "dealer": dealer,
              "vulnerability": vulnerability, "auction": auction}
    encoded = TOKENIZER.encode_auction_ls([record])
    return TOKENIZER.encode_batch_bid_turn(*encoded)


@pytest.mark.parametrize(
    "dealer, auction, to_act",
    [("NORTH", [], Seat.NORTH),
     ("NORTH", ["1C"], Seat.EAST),
     ("EAST", ["P", "1H"], Seat.WEST),
     ("WEST", ["P", "P", "1S"], Seat.SOUTH),
     ("SOUTH", ["1C", "P", "P", "X", "XX"], Seat.WEST)],
)
def test_turn_view_picks_player_to_act(dealer, auction, to_act):
    """Hand and vulnerability are those of seat (dealer + len) % 4,
    also when the count wraps past West."""
    deals, vulns, _, _ = _turn_view(dealer, "NS", auction)
    assert torch.equal(deals[0], _seat_suit(to_act))
    ns_side = to_act.is_same_side(Seat.NORTH)
    assert vulns.tolist() == [2 if ns_side else 3]


def test_turn_view_batch_mixed_lengths():
    """Each row of a padded batch uses its own auction length."""
    records = [
        {"deal": KNOWN_HAND, "dealer": "NORTH",
         "vulnerability": "EW", "auction": ["1C", "P", "1H"]},
        {"deal": KNOWN_HAND, "dealer": "NORTH",
         "vulnerability": "EW", "auction": ["P"]},
        {"deal": KNOWN_HAND, "dealer": "EAST",
         "vulnerability": "BOTH", "auction": []},
    ]
    encoded = TOKENIZER.encode_auction_ls(records)
    deals, vulns, auctions, labels = TOKENIZER.encode_batch_bid_turn(
        *encoded
    )
    assert deals.shape == (3, CARDS_PER_DEAL)
    for row, seat in enumerate([Seat.WEST, Seat.EAST, Seat.EAST]):
        assert torch.equal(deals[row], _seat_suit(seat))
    assert vulns.tolist() == [2, 2, 1]
    assert torch.equal(auctions, encoded[3])
    expected_labels, _ = TOKENIZER.label_players_calls(encoded[3])
    assert torch.equal(labels, expected_labels)


def test_turn_view_sampled_deal():
    """On a random deal the chosen row is the acting seat's hand."""
    record = {"deal": DEAL.to_dict(), "dealer": "SOUTH",
              "vulnerability": "NONE", "auction": ["P", "1NT"]}
    encoded = TOKENIZER.encode_auction_ls([record])
    deals, _, _, _ = TOKENIZER.encode_batch_bid_turn(*encoded)
    assert torch.equal(deals[0], encoded[0][0, Seat.NORTH])
