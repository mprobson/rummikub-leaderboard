import unittest

from rummikub.engine import (
    Game,
    GameConfig,
    IllegalMoveError,
    check_move,
    hand_total,
    is_valid_board,
    is_valid_set,
    played_tiles,
    score_game,
)
from rummikub.tiles import JOKER, new_deck, tile_value


class TestDeck(unittest.TestCase):
    def test_deck_composition(self):
        deck = new_deck()
        self.assertEqual(len(deck), 106)
        self.assertEqual(deck.count(JOKER), 2)
        self.assertEqual(deck.count("7R"), 2)
        self.assertEqual(len(set(deck) - {JOKER}), 52)

    def test_tile_value(self):
        self.assertEqual(tile_value("7R"), 7)
        self.assertEqual(tile_value("13K"), 13)
        self.assertEqual(tile_value(JOKER), 30)


class TestSetValidation(unittest.TestCase):
    def test_valid_run(self):
        self.assertTrue(is_valid_set(["3B", "4B", "5B"]))
        self.assertTrue(is_valid_set([f"{n}R" for n in range(1, 14)]))  # 1..13

    def test_run_with_joker(self):
        self.assertTrue(is_valid_set(["3B", JOKER, "5B"]))
        self.assertTrue(is_valid_set([JOKER, "4B", "5B"]))
        self.assertTrue(is_valid_set(["1R", JOKER, "3R", "4R"]))

    def test_invalid_runs(self):
        self.assertFalse(is_valid_set(["3B", "4B"]))               # too short
        self.assertFalse(is_valid_set(["3B", "5B", JOKER, "8B"]))   # gap too large
        self.assertFalse(is_valid_set(["3B", "4B", "4B"]))          # duplicate
        self.assertFalse(is_valid_set(["3B", "4R", "5B"]))          # mixed colors
        # a run of 14 tiles (1..13 plus a joker) exceeds the max run length of 13
        self.assertFalse(is_valid_set([f"{n}R" for n in range(1, 14)] + [JOKER]))

    def test_valid_group(self):
        self.assertTrue(is_valid_set(["1R", "1B", "1Y"]))
        self.assertTrue(is_valid_set(["7R", "7B", "7Y", "7K"]))
        self.assertTrue(is_valid_set(["1R", "1B", JOKER]))

    def test_invalid_groups(self):
        self.assertFalse(is_valid_set(["1R", "1B", "1R"]))                    # dup color
        self.assertFalse(is_valid_set(["1R", "1B", "2Y"]))                    # mixed numbers
        self.assertFalse(is_valid_set(["1R", "1B", "1Y", "1K", JOKER]))       # 5 tiles
        self.assertFalse(is_valid_set(["1R", "1B"]))                          # too short

    def test_board(self):
        self.assertTrue(is_valid_board([["3B", "4B", "5B"], ["1R", "1Y", "1K"]]))
        self.assertTrue(is_valid_board([]))
        self.assertFalse(is_valid_board([["3B", "4B"]]))
        self.assertFalse(is_valid_board("not a list"))


class TestCheckMove(unittest.TestCase):
    def setUp(self):
        self.old_board = [["3B", "4B", "5B"]]
        self.old_hand = ["7R", "8R", "9R", "1K"]

    def test_simple_new_meld(self):
        new_board = self.old_board + [["7R", "8R", "9R"]]
        ok, reason, played = check_move(
            self.old_board, self.old_hand, new_board, ["1K"], has_melded=True
        )
        self.assertTrue(ok, reason)
        self.assertEqual(played, ["7R", "8R", "9R"])

    def test_tiles_not_conserved(self):
        new_board = self.old_board + [["7R", "8R", "9R"]]
        ok, reason, _ = check_move(
            self.old_board, self.old_hand, new_board, ["1K", "2K"], has_melded=True
        )
        self.assertFalse(ok)
        self.assertIn("conserved", reason)

    def test_invalid_set_rejected(self):
        new_board = self.old_board + [["7R", "8R"]]
        ok, reason, _ = check_move(
            self.old_board, self.old_hand, new_board, ["9R", "1K"], has_melded=True
        )
        self.assertFalse(ok)
        self.assertIn("invalid set", reason)

    def test_initial_meld_below_minimum(self):
        new_board = self.old_board + [["7R", "8R", "9R"]]  # 24 points < 30
        ok, reason, _ = check_move(
            self.old_board, self.old_hand, new_board, ["1K"], has_melded=False
        )
        self.assertFalse(ok)
        self.assertIn("initial meld", reason)

    def test_initial_meld_ok(self):
        hand = ["7R", "8R", "9R", "10R", "1K"]
        new_board = self.old_board + [["7R", "8R", "9R", "10R"]]  # 34 points
        ok, reason, played = check_move(
            self.old_board, hand, new_board, ["1K"], has_melded=False
        )
        self.assertTrue(ok, reason)
        self.assertEqual(sum(tile_value(t) for t in played), 34)

    def test_pass_is_legal_and_plays_nothing(self):
        ok, reason, played = check_move(
            self.old_board, self.old_hand, self.old_board, self.old_hand, has_melded=True
        )
        self.assertTrue(ok, reason)
        self.assertEqual(played, [])

    def test_rearrange_existing_board(self):
        # Break the 3-4-5B run, extend it to 2..6B with hand tiles, and meld
        # the 1s group from the hand. Existing board tiles may be reused.
        hand = ["1R", "1Y", "1K", "2B", "6B"]
        new_board = [["1R", "1Y", "1K"], ["2B", "3B", "4B", "5B", "6B"]]
        ok, reason, played = check_move(
            self.old_board, hand, new_board, [], has_melded=True
        )
        self.assertTrue(ok, reason)
        self.assertEqual(played, ["2B", "6B", "1K", "1R", "1Y"])  # sorted by (color, number)

    def test_played_tiles_multiset(self):
        self.assertEqual(
            played_tiles(["5R", "5R", "7R"], ["5R"]), ["5R", "7R"]
        )


class TestGameFlow(unittest.TestCase):
    def test_deal(self):
        g = Game(["a", "b"], GameConfig(seed=42))
        self.assertEqual(len(g.hands["a"]), 14)
        self.assertEqual(len(g.hands["b"]), 14)
        self.assertEqual(len(g.stock), 106 - 28)
        self.assertEqual(g.current_player, "a")
        self.assertEqual(g.turn_no, 0)
        self.assertFalse(g.over)

    def test_player_count_validation(self):
        with self.assertRaises(ValueError):
            Game(["only-one"], GameConfig(seed=1))
        with self.assertRaises(ValueError):
            Game(["a", "a"], GameConfig(seed=1))

    def test_play_out_and_scoring(self):
        g = Game(["a", "b"], GameConfig(seed=1))
        g.board = [["3B", "4B", "5B"]]
        g.hands["a"] = ["7R", "8R", "9R", "10R"]
        g.melded.add("a")
        result = g.play("a", [["3B", "4B", "5B"], ["7R", "8R", "9R", "10R"]], [])
        self.assertEqual(result["played"], ["7R", "8R", "9R", "10R"])
        self.assertTrue(g.over)
        self.assertEqual(g.winner, "a")
        self.assertEqual(g.end_reason, "emptied hand")
        scores = score_game(g)
        self.assertEqual(scores["a"], hand_total(g.hands["b"]))
        self.assertEqual(scores["b"], -hand_total(g.hands["b"]))

    def test_wrong_turn_rejected(self):
        g = Game(["a", "b"], GameConfig(seed=1))
        with self.assertRaises(IllegalMoveError):
            g.play("b", [], [])

    def test_illegal_play_leaves_state_unchanged(self):
        g = Game(["a", "b"], GameConfig(seed=1))
        g.board = [["3B", "4B", "5B"]]
        g.hands["a"] = ["7R", "8R"]
        before = [list(s) for s in g.board]
        with self.assertRaises(IllegalMoveError):
            g.play("a", g.board + [["7R", "8R"]], [])
        self.assertEqual(g.board, before)
        self.assertEqual(g.current_player, "a")
        self.assertFalse(g.over)

    def test_draw_takes_from_stock_and_advances(self):
        g = Game(["a", "b"], GameConfig(seed=1))
        n = len(g.stock)
        tile = g.draw("a")
        self.assertIsNotNone(tile)
        self.assertEqual(len(g.stock), n - 1)
        self.assertEqual(len(g.hands["a"]), 15)
        self.assertEqual(g.current_player, "b")
        self.assertEqual(g.turn_no, 1)

    def test_stock_exhaustion_ends_game(self):
        g = Game(["a", "b"], GameConfig(seed=1))
        g.stock = []
        g.hands["a"] = ["5R"]
        g.hands["b"] = ["9R"]
        self.assertIsNone(g.draw("a"))
        self.assertTrue(g.over)
        self.assertEqual(g.winner, "a")
        self.assertIn("stock exhausted", g.end_reason)

    def test_cannot_score_unfinished_game(self):
        g = Game(["a", "b"], GameConfig(seed=1))
        with self.assertRaises(ValueError):
            score_game(g)


class TestForfeitAndEndings(unittest.TestCase):
    def test_forfeit_draws_penalty_and_advances(self):
        g = Game(["a", "b"], GameConfig(seed=1))
        n = len(g.stock)
        g.forfeit("a", 3)
        self.assertEqual(len(g.hands["a"]), 17)
        self.assertEqual(len(g.stock), n - 3)
        self.assertEqual(g.current_player, "b")
        self.assertFalse(g.over)

    def test_forfeit_can_exhaust_stock_and_end_game(self):
        g = Game(["a", "b"], GameConfig(seed=1))
        g.stock = ["5R"]
        g.hands["a"] = ["9R"]
        g.hands["b"] = ["2K"]
        g.forfeit("a", 3)
        self.assertTrue(g.over)
        self.assertEqual(g.winner, "b")  # lowest hand total

    def test_forfeit_with_penalty_1_is_exactly_a_draw(self):
        for seed in (1, 2, 3):
            g1 = Game(["a", "b"], GameConfig(seed=seed))
            g2 = Game(["a", "b"], GameConfig(seed=seed))
            g1.draw("a")
            g2.forfeit("a", 1)
            self.assertEqual(g1.hands["a"], g2.hands["a"])
            self.assertEqual(g1.stock, g2.stock)
            self.assertEqual(g1.current_player, g2.current_player)
            self.assertEqual(g1.over, g2.over)
        # stock edge: one tile left — both must leave the game running
        g1 = Game(["a", "b"], GameConfig(seed=1)); g1.stock = ["5R"]
        g2 = Game(["a", "b"], GameConfig(seed=1)); g2.stock = ["5R"]
        g1.draw("a")
        g2.forfeit("a", 1)
        self.assertEqual((g1.over, g1.winner), (g2.over, g2.winner))
        self.assertFalse(g1.over)
        # empty stock: both end the game the same way
        g1 = Game(["a", "b"], GameConfig(seed=1)); g1.stock = []
        g2 = Game(["a", "b"], GameConfig(seed=1)); g2.stock = []
        g1.draw("a")
        g2.forfeit("a", 1)
        self.assertEqual((g1.over, g1.winner, g1.end_reason),
                         (g2.over, g2.winner, g2.end_reason))
        self.assertTrue(g1.over)

    def test_end_by_lowest_hand(self):
        g = Game(["a", "b"], GameConfig(seed=1))
        g.hands["a"] = ["2R"]
        g.hands["b"] = ["9R"]
        g.end_by_lowest_hand()
        self.assertTrue(g.over)
        self.assertEqual(g.winner, "a")
        self.assertIn("lowest hand", g.end_reason)


if __name__ == "__main__":
    unittest.main()
