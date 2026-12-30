from typing import Dict, List, Tuple, Union

import torch
import torch.nn as nn

from consts.cards import (
    MIN_RANK,
    CARDS_PER_SUIT,
    CARDS_PER_DEAL,
    Seat,
    Vulnerability
)

from consts.tokens import (
    N_CALLS,
    PAD,
    STRING, 
    CALL,
    BidStrain,
    BidNoStrain,
    PlayerLabels
)

from consts.bidding import (
    PASSES_TO_END_AFTER_BID,
    PASSES_TO_END_PASSED_OUT,
    Strain
)

from models.bidding.call import Call
from models.cards import Deal, Hand

NO_STRAIN_BIDS_LEN = len(BidNoStrain)
STRAIN_BIDS_LEN =  len(BidStrain)

class AuctionTokenizer:
    """Stateless mapping between bridge objects (deals, vulnerability,
    calls) and tensors fed to the bidding model. Only calls are ever
    decoded back: the model outputs calls, the rest stays in the env."""

    def encode_auction_ls(
            self,
            auction_ls: List[Dict[str, str]]
    ) -> Tuple[torch.tensor]:
        """Encode a batch of recorded auctions.

        Input: list of dicts with keys 'deal', 'dealer',
        'vulnerability', 'auction' (list of call strings).
        Output: (deals (B, 4, 52) float multi-hot per seat,
        dealers (B,) seat ids, vulns (B, 4) relative vulnerability
        per seat, auctions (B, L) call tokens padded with PAD).
        """
        encoded_deals = []
        encoded_dealers = []
        encoded_vulns = []
        encoded_auctions = []

        for auction in auction_ls:
            encoded_deals.append(auction["deal"])
            encoded_dealers.append(auction["dealer"])
            encoded_vulns.append(auction["vulnerability"])
            encoded_auctions.append(auction["auction"])

        encoded_deals = self.deals_multi_hot_encoding(
           encoded_deals, 
        )
        encoded_dealers = torch.tensor(
            [Seat[dealer].value for dealer in encoded_dealers]
        )
        encoded_vulns = self.batch_vuln_encoding(
            encoded_vulns
        )
        encoded_auctions = self.encode_bid_seqs_ls(
            encoded_auctions
        )

        return encoded_deals, encoded_dealers, \
            encoded_vulns, encoded_auctions

    def encode_batch_bid_turn(
            self,
            encoded_deals: torch.tensor,
            encoded_dealers: torch.tensor,
            encoded_vulns: torch.tensor,
            encoded_auctions: torch.tensor,
            players_nb: int = len(Seat)
    ) -> Tuple[torch.tensor]:
        """Build per-player turn views from encoded batch tensors.

        Input: outputs of `encode_auction_ls`.
        Output: tuple of tensors of the player-to-act view:
        deals (B, 52), vulns (B,), auctions (B, L), labels (B, L).
        """
        players_calls, calls_length = self.label_players_calls(
            encoded_auctions
        )

        player_idx = torch.arange(len(encoded_dealers))
        player_turn = torch.remainder(
            encoded_dealers + calls_length,
            players_nb)
        
        players_deals = encoded_deals[player_idx, player_turn,:]
        players_vuln = encoded_vulns[player_idx, player_turn]

        return players_deals, players_vuln, \
            encoded_auctions, players_calls
        
    def encode_bid_seqs_ls(
            self,
            bid_seq_ls: List[Union[List[str], List[Call]]]
    ) -> torch.tensor:
        """Encode and right-pad many auctions.

        Input: list of auctions, each a list of call strings or Calls.
        Output: (B, L) tensor of call tokens, padded with PAD.
        """
        bid_seq_ls_tokens = []
        for bid_seq in bid_seq_ls:
            bid_seq_ls_tokens.append(
                self.encode_bid_seq(bid_seq)
            )

        torch_bid_seq = nn.utils.rnn.pad_sequence(
            bid_seq_ls_tokens,
            batch_first=True,
            padding_value=PAD,
        )

        return torch_bid_seq

    def encode_bid_seq(
        self,
        bid_seq: Union[List[str], List[Call]]
    ) -> torch.tensor:
        """Encode one auction.

        Input: list of call strings or Calls.
        Output: (L,) tensor of call tokens.
        """
        token_ls = []
        for call in bid_seq:
            token_ls.append(self.encode_call(call))

        return torch.tensor(token_ls, dtype=torch.long)

    def encode_call(self, call: Union[str, Call]) -> int:
        """Encode one call (str like '1NT' or Call) -> int token:
        P=0, X=1, XX=2, bids 3..37 ordered by rank."""
        if isinstance(call, str):
            call = Call.from_str(call)
        
        if call.is_double:
            return BidNoStrain.DOUBLE.value
        elif call.is_redouble:
            return BidNoStrain.REDOUBLE.value
        elif call.is_bid:
            return self._encode_bid_call(call)
        else:
            return BidNoStrain.PASS.value

    def _encode_bid_call(self, call: Call) -> int:
        """Encode a level-strain bid (Call) -> int token
        3 + 5 * (level - 1) + BidStrain."""
        strain_int = BidStrain[call.strain.name].value
        call_token = NO_STRAIN_BIDS_LEN + STRAIN_BIDS_LEN * (call.level - 1) + strain_int

        return call_token

    def decode_bid_seqs_batch(
        self,
        bid_seqs_batch: torch.tensor,
        call_output: str = STRING
    ) -> Union[List[List[str]], List[List[Call]]]:
        """Decode a batch of padded auctions.

        Input: (B, L) tensor of call tokens; `call_output` is STRING
        or CALL.
        Output: list of B auctions (str or Call lists), PAD dropped.
        """
        decoded_batch = []
        bid_seqs_ls = bid_seqs_batch.tolist()

        for bid_seq in bid_seqs_ls:
            decoded_batch.append(
                self.decode_bid_seq(
                    bid_seq,
                    call_output=call_output
                )
            )

        return decoded_batch

    def decode_bid_seq(
        self,
        bid_seq: List[int],
        call_output: str = STRING
    ) -> Union[List[str], List[Call]]:
        """Decode one auction (list[int] tokens), stopping at PAD
        -> list of call strings or Calls (per `call_output`)."""
        
        decoded_bid_seq = []
        for bid in bid_seq:
            if bid == PAD:
                break
            decoded_bid = self.decode_call(
                bid,
                call_output=call_output
            )
            decoded_bid_seq.append(decoded_bid)

        return decoded_bid_seq

    def decode_call(
            self,
            call_token: int,
            call_output: str = STRING
        ) -> Union[str, Call]:
        """Decode one call token (int) -> str (STRING) or Call (CALL).
        Raises ValueError for an unknown `call_output`."""
        if call_token == BidNoStrain.PASS.value:
            call = Call.make_pass()
        elif call_token == BidNoStrain.DOUBLE.value:
            call = Call.double()
        elif call_token == BidNoStrain.REDOUBLE.value:
            call = Call.redouble()
        else:
            if not 0 <= call_token < PAD:
                raise ValueError("Call out of level 7")
            level = ((call_token - NO_STRAIN_BIDS_LEN) // STRAIN_BIDS_LEN) + 1
            bid_strain_int = (call_token - NO_STRAIN_BIDS_LEN) % STRAIN_BIDS_LEN
            strain = Strain[BidStrain(bid_strain_int).name]
            call = Call.bid(level=level, strain=strain)
        if call_output == STRING:
            return str(call)
        elif call_output == CALL:
            return call
        else:
            raise ValueError(f"Inproper decoding type: should be one of {STRING} or {CALL}")

    def label_players_calls(
            self,
            encoded_bid_seq: torch.tensor,
            players_nb: int = len(Seat)
    ) -> Tuple[torch.tensor, torch.tensor]:
        """Label who made each call, relative to the player to act
        after the last real call of each row (PlayerLabels: 0 me,
        1 LHO, 2 partner, 3 RHO): label(i) = (i - len) % players_nb.

        Input: (L,) or (B, L) tensor of call tokens, right-padded
        with PAD.
        Output: - long tensor of the same shape with player labels;
        PAD positions hold PAD.
        - lengths of auction without padding
        """
        lengths = (encoded_bid_seq != PAD).sum(dim=-1, keepdim=True)
        positions = torch.arange(encoded_bid_seq.shape[-1])
        labels = torch.remainder(positions - lengths, players_nb)
        players_calls = labels.masked_fill(encoded_bid_seq == PAD, PAD)
        
        return players_calls, lengths.squeeze(-1)

    def auction_over(self, encoded_bid_seq: torch.Tensor) -> torch.Tensor:
        """Whether each auction has ended: four passes, or three
        passes after a bid.

        Input: (L,) or (B, L) call tokens, right-padded with PAD.
        Output: () or (B,) bool tensor.
        """
        calls, single = self._as_batch(encoded_bid_seq)
        is_call = calls != PAD
        lengths = is_call.sum(dim=-1)
        has_bid = (is_call & (calls >= NO_STRAIN_BIDS_LEN)).any(dim=-1)

        back = torch.arange(1, PASSES_TO_END_AFTER_BID + 1)
        tail_idx = lengths.unsqueeze(-1) - back
        tail = torch.gather(calls, -1, tail_idx.clamp(min=0))
        tail_passes = (
            (tail_idx >= 0) & (tail == BidNoStrain.PASS)
        ).all(dim=-1)

        passed_out = ~has_bid & (lengths >= PASSES_TO_END_PASSED_OUT)
        over = passed_out | (has_bid & tail_passes)

        return over.squeeze(0) if single else over

    def legal_mask(self, encoded_bid_seq: torch.Tensor) -> torch.Tensor:
        """Legal calls of the seat to act after each auction.

        Pass while the auction runs; a bid above the last bid; X of
        an opponent's undoubled bid; XX of an opponent's double.

        Input: (L,) or (B, L) call tokens, right-padded with PAD.
        Output: (N_CALLS,) or (B, N_CALLS) bool tensor indexed by call
        token; all False once the auction is over.
        """
        calls, single = self._as_batch(encoded_bid_seq)
        is_call = calls != PAD
        tokens = torch.arange(N_CALLS)

        last_bid_pos, last_bid = self._last_matching(
            calls, is_call & (calls >= NO_STRAIN_BIDS_LEN)
        )
        bids = (tokens >= NO_STRAIN_BIDS_LEN) & (
            tokens > last_bid.unsqueeze(-1)
        )

        last_pos, last = self._last_matching(
            calls, is_call & (calls != BidNoStrain.PASS)
        )
        labels, _ = self.label_players_calls(calls)
        last_label = torch.gather(
            labels, -1, last_pos.clamp(min=0).unsqueeze(-1)
        ).squeeze(-1)
        by_opponent = (last_pos >= 0) & (
            (last_label == PlayerLabels.LHO)
            | (last_label == PlayerLabels.RHO)
        )

        mask = bids.clone()
        mask[:, BidNoStrain.PASS] = True
        mask[:, BidNoStrain.DOUBLE] = by_opponent & (
            last >= NO_STRAIN_BIDS_LEN
        )
        mask[:, BidNoStrain.REDOUBLE] = by_opponent & (
            last == BidNoStrain.DOUBLE
        )
        mask &= ~self.auction_over(calls).unsqueeze(-1)

        return mask.squeeze(0) if single else mask

    def _as_batch(
            self,
            encoded_bid_seq: torch.Tensor
    ) -> Tuple[torch.Tensor, bool]:
        """(L,) or (B, L) call tokens -> ((B, L') tokens right-padded
        with PAD to at least PASSES_TO_END_AFTER_BID columns, whether
        the input was a single auction)."""
        single = encoded_bid_seq.dim() == 1
        calls = encoded_bid_seq.unsqueeze(0) if single else encoded_bid_seq
        missing = max(0, PASSES_TO_END_AFTER_BID - calls.shape[-1])
        calls = nn.functional.pad(calls, (0, missing), value=PAD)

        return calls, single

    def _last_matching(
            self,
            calls: torch.Tensor,
            matches: torch.Tensor
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """Last call of each row where `matches` holds ((B, L) tokens,
        (B, L) bool) -> ((B,) position, (B,) token), both -1 if no
        call matches."""
        positions = torch.arange(calls.shape[-1])
        last_pos = torch.where(matches, positions, -1).max(dim=-1).values
        last = torch.gather(
            calls, -1, last_pos.clamp(min=0).unsqueeze(-1)
        ).squeeze(-1)
        last = torch.where(last_pos >= 0, last, -1)

        return last_pos, last

    def deals_multi_hot_encoding(
            self,
            deals: Union[List[dict[str, str]], List[Deal], dict[str, str], Deal]
    ) -> torch.tensor:
        """Multi-hot encode the four hands of one deal or of a list.

        Input: Deal / deal dict, or a list of them.
        Output: (4, 52) float tensor for one deal, (B, 4, 52) for a
        list; row = Seat, column = 13 * suit + rank - 2.
        """
        if isinstance(deals, list):
            encoding = torch.zeros(
                len(deals), 
                len(Seat), 
                CARDS_PER_DEAL
            )
            deals_ids = [i for i in range(len(deals)) 
                         for j in range(CARDS_PER_DEAL)]
            seats_ids = []
            seats_cards_ids = []
            for deal in deals:
                seats_row, seats_cards = self.deal_multi_hot_encoding(
                    deal
                )
                seats_ids.extend(seats_row)
                seats_cards_ids.extend(seats_cards)
            encoding[deals_ids, seats_ids, seats_cards_ids] = 1
        else:
            encoding = torch.zeros(
                len(Seat),
                CARDS_PER_DEAL
            )
            seats_row, seats_cards = self.deal_multi_hot_encoding(
                    deals
                )
            encoding[seats_row, seats_cards] = 1

        return encoding

    def deal_multi_hot_encoding(
            self,
            deal: Union[dict[str, str], Deal]
    ) -> Tuple[List[int], List[int]]:
        """Indices of the ones of a deal's multi-hot encoding.

        Input: Deal or deal dict.
        Output: (seat ids, card ids), 52 entries each.
        """
        seats_row = []
        seats_cards = []

        if isinstance(deal, dict):
            deal = Deal.from_dict(deal)

        for seat in Seat:
            seat_cards = self.hand_multi_hot_encoding(
                deal.hands[seat]
            )
            seats_row.extend([seat.value] * CARDS_PER_SUIT)
            seats_cards.extend(seat_cards)

        return seats_row, seats_cards

    def hand_multi_hot_encoding(
            self,
            hand: Hand            
    ) -> List[int]:
        """Card ids of a hand (Hand) -> list[int] of 13 ids in
        0..51, id = 13 * suit + rank - 2."""
        cards_list = []

        for card in hand.cards:
            card_code = \
                CARDS_PER_SUIT * card.suit.value + card.rank - MIN_RANK
            cards_list.append(card_code)

        return cards_list

    def batch_vuln_encoding(
            self,
            vuln: Union[int, list[int],
                        str, list[str],
                        Vulnerability, list[Vulnerability]]
    ) -> torch.tensor:
        """Relative vulnerability of every seat.

        Input: one vulnerability (int, name or Vulnerability) or a
        list of them.
        Output: (4,) or (B, 4) tensor indexed by Seat: 0 none,
        1 both, 2 only we vulnerable, 3 only they vulnerable.
        """
        if isinstance(vuln, list):
            vuln = [self.vuln_to_int(v) for v in vuln]
            vuln = [self.int_vuln_to_encoding(v) for v in vuln]
        else:
            vuln = self.int_vuln_to_encoding(
                self.vuln_to_int(vuln)
            )

        return torch.tensor(vuln)

    def vuln_to_int(
            self,
            vuln: Union[int, str, Vulnerability]
    ) -> int:
        """Vulnerability as int, name or enum -> its int code."""
        if isinstance(vuln, str):
            return Vulnerability[vuln].value
        
        elif isinstance(vuln, Vulnerability):
            return vuln.value

        else:
            return vuln

    def int_vuln_to_encoding(
            self,
            int_vuln: int
    ) -> List[int]:
        """Vulnerability int code -> list of 4 relative vulnerability
        labels indexed by Seat (see `batch_vuln_encoding`)."""
        if int_vuln == Vulnerability.NONE.value:
            return [0] * len(Seat)
        elif int_vuln == Vulnerability.BOTH.value:
            return [1] * len(Seat)
        elif int_vuln == Vulnerability.NS.value:
            return [2,3] * (len(Seat) // 2)
        else:
            return [3, 2] * (len(Seat) // 2)
        