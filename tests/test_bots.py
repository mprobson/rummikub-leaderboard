import json
import random
import unittest

from rummikub import protocol
from rummikub.bots import enumerate_moves, greedy_bot, random_legal_bot
from rummikub.engine import Game, GameConfig
from rummikub.protocol import STATUS_DRAW, STATUS_OK
from rummikub.runner import classify_text


class TestEnumerateMoves(unittest.TestCase):
    def test_initial_meld_minimum_enforced(self):
        # a 1-1-1 group is only 3 points: not playable before the initial meld
        moves = enumerate_moves([], ["1R", "1B", "1Y", "9K"], melded=False, min_meld=30)
        self.assertEqual(moves, [])
        moves = enumerate_moves([], ["1R", "1B", "1Y", "9K"], melded=True, min_meld=30)
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0][1], ["9K"])

    def test_extensions_only_after_meld(self):
        board = [["3B", "4B", "5B"]]
        moves = enumerate_moves(board, ["6B"], melded=False, min_meld=30)
        self.assertEqual(moves, [])  # extending the board doesn't count toward the initial 30
        moves = enumerate_moves(board, ["6B"], melded=True, min_meld=30)
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0][0], [["3B", "4B", "5B", "6B"]])


class TestBotsProduceLegalMoves(unittest.TestCase):
    def check_bot(self, fn, seeds=range(10)):
        for seed in seeds:
            g = Game(["a", "b"], GameConfig(seed=seed))
            doc = protocol._turn_doc(
                game_id="t", turn=0, player_id="a", you_melded=False,
                board=g.board, hand=g.hands["a"], players=g.players_view(),
                rules={"initial_meld_minimum": 30}, limits={"time_limit_seconds": 1.0, "max_cores": 2},
            )
            out = classify_text(g, "a", doc, json.dumps(fn(doc)))
            self.assertIn(out.status, (STATUS_OK, STATUS_DRAW), f"seed {seed}")

    def test_random_legal_bot(self):
        self.check_bot(random_legal_bot(random.Random(1)))

    def test_greedy_bot(self):
        self.check_bot(greedy_bot(random.Random(1)))


if __name__ == "__main__":
    unittest.main()
