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
    PAD,
    STRING, 
    CALL,
    BidStrain,
    BidNoStrain
)

from consts.bidding import Strain

from models.bidding.call import Call
from models.cards import Deal, Hand

NO_STRAIN_BIDS_LEN = len(BidNoStrain)
STRAIN_BIDS_LEN =  len(BidStrain)

class AuctionTokenizer:

    def encode_auction_ls(
            self,
            auction_ls: List[Dict[str, str]]
    ) -> torch.tensor:
        """
        takes dicts with deal, dealer, vuln, auction
        and returns encoded deal, vuln, dealer, auction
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

    
    def encode_bid_seqs_ls(
            self,
            bid_seq_ls: List[Union[List[str], List[Call]]]
    ) -> torch.tensor:
        """Returns padded list of bid_sequences"""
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
        """Bidding sequence calls encoding"""
        token_ls = []
        for call in bid_seq:
            token_ls.append(self.encode_call(call))

        return torch.tensor(token_ls)

    def encode_call(self, call: Union[str, Call]) -> int:
        """Call encoding - it can be Call or string as well"""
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
        """Encodes bid call"""
        strain_int = BidStrain[call.strain.name].value
        call_token = NO_STRAIN_BIDS_LEN + STRAIN_BIDS_LEN * (call.level - 1) + strain_int

        return call_token

    def decode_bid_seqs_batch(
        self,
        bid_seqs_batch: torch.tensor,
        call_output: str = STRING
    ):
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
        """Decodes single bidding to str or Call list"""
        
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
        """Decodes single call to str or Call"""
        if call_token == BidNoStrain.PASS.value:
            call = Call.make_pass()
        elif call_token == BidNoStrain.DOUBLE.value:
            call = Call.double()
        elif call_token == BidNoStrain.REDOUBLE.value:
            call = Call.redouble()
        else:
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
    ) -> torch.tensor:
        """encodes who bidded:
        0 - me, 1 - left hand opponent,
        2 - partner, 3 - right hand opponent"""
        bid_seq_len = encoded_bid_seq.shape[-1]
        bid_seq_players = torch.remainder(
            players_nb - 1 - torch.arange(bid_seq_len),
            players_nb
        )
        bid_seq_players = torch.flip(
            bid_seq_players,
            dims=[0]
        )
        if len(encoded_bid_seq.shape) > 1:
            bid_seq_players = bid_seq_players.repeat(
                encoded_bid_seq.shape[0], 1)

        return bid_seq_players

    def deals_multi_hot_encoding(
            self,
            deals: Union[List[dict[str, str]], List[Deal], dict[str, str], Deal]
    ) -> torch.tensor:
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
        """ 0 for None, 1 for both,
            2 for us and 3 for opponents 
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
        if int_vuln == Vulnerability.NONE.value:
            return [0] * len(Seat)
        elif int_vuln == Vulnerability.BOTH.value:
            return [1] * len(Seat)
        elif int_vuln == Vulnerability.NS.value:
            return [2,3] * (len(Seat) // 2)
        else:
            return [3, 2] * (len(Seat) // 2)


        
        

                

            
    






    


        


