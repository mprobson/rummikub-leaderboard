import json
import unittest

from rummikub.engine import Game, GameConfig, check_move
from rummikub.protocol import (
    MSG_DRAW,
    MSG_MOVE,
    MSG_READY,
    STATUS_DRAW,
    STATUS_OK,
    ProtocolError,
    build_turn_input,
    game_over_message,
    init_message,
    parse_player_output,
    parse_reply,
    turn_message,
)


def make_input(**overrides):
    g = Game(["alice", "bot"], GameConfig(seed=7))
    kwargs = dict(
        game_id="r1-g1",
        turn=g.turn_no,
        player_id="alice",
        you_melded=False,
        board=g.board,
        hand=g.hands["alice"],
        players=g.players_view(),
        rules={"initial_meld_minimum": 30},
        limits={"time_limit_seconds": 1.0, "max_cores": 2},
    )
    kwargs.update(overrides)
    return build_turn_input(**kwargs)


class TestBuildInput(unittest.TestCase):
    def test_schema(self):
        doc = json.loads(make_input())
        self.assertEqual(doc["you"], "alice")
        self.assertIs(doc["you_melded"], False)
        self.assertEqual(doc["game_id"], "r1-g1")
        self.assertEqual(doc["turn"], 0)
        self.assertEqual(doc["limits"], {"time_limit_seconds": 1.0, "max_cores": 2})
        self.assertEqual(doc["rules"], {"initial_meld_minimum": 30})
        self.assertEqual(
            doc["players"],
            [{"id": "alice", "tiles_left": 14}, {"id": "bot", "tiles_left": 14}],
        )
        self.assertIsInstance(doc["board"], list)
        self.assertEqual(len(doc["hand"]), 14)

    def test_is_single_json_document(self):
        text = make_input()
        self.assertEqual(json.loads(text), json.loads(text.strip()))


class TestParseOutput(unittest.TestCase):
    def test_draw(self):
        status, board, hand = parse_player_output('{"draw": true}')
        self.assertEqual(status, STATUS_DRAW)
        self.assertIsNone(board)
        self.assertIsNone(hand)

    def test_play(self):
        out = json.dumps({"board": [["3B", "4B", "5B"]], "hand": ["1K"]})
        status, board, hand = parse_player_output(out)
        self.assertEqual(status, STATUS_OK)
        self.assertEqual(board, [["3B", "4B", "5B"]])
        self.assertEqual(hand, ["1K"])

    def test_tiles_are_normalized(self):
        status, board, _ = parse_player_output('{"board": [["3b","4b","5b"]], "hand": []}')
        self.assertEqual(status, STATUS_OK)
        self.assertEqual(board, [["3B", "4B", "5B"]])

    def test_bad_json(self):
        with self.assertRaises(ProtocolError):
            parse_player_output("not json {")

    def test_wrong_shapes(self):
        for bad in [
            "[]",
            '"hello"',
            '{"foo": 1}',
            '{"draw": false}',
            '{"draw": true, "board": []}',
            '{"board": "x", "hand": []}',
            '{"board": [["3B"]], "hand": "x"}',
        ]:
            with self.subTest(bad=bad):
                with self.assertRaises(ProtocolError):
                    parse_player_output(bad)

    def test_invalid_tile_code(self):
        with self.assertRaises(ProtocolError):
            parse_player_output('{"board": [["99R", "4B", "5B"]], "hand": []}')
        with self.assertRaises(ProtocolError):
            parse_player_output('{"board": [], "hand": ["xR"]}')


class TestEndToEnd(unittest.TestCase):
    def test_output_flows_through_engine(self):
        """A parsed play must be checkable by the engine against the input state."""
        doc = json.loads(make_input())
        hand = doc["hand"]
        # Construct a legal play for alice from her dealt hand: find any valid
        # meld of >= 30 points, or fall back to a draw.
        import itertools

        from rummikub.engine import is_valid_set
        from rummikub.tiles import tile_value

        move = None
        for r in range(3, len(hand) + 1):
            for combo in itertools.combinations(hand, r):
                if is_valid_set(list(combo)) and sum(tile_value(t) for t in combo) >= 30:
                    move = list(combo)
                    break
            if move:
                break
        if move is None:
            status, _, _ = parse_player_output('{"draw": true}')
            self.assertEqual(status, STATUS_DRAW)
        else:
            # multiset-remove the played tiles from the hand
            remaining = list(hand)
            for t in move:
                remaining.remove(t)
            out = json.dumps({"board": [move], "hand": remaining})
            status, board, new_hand = parse_player_output(out)
            self.assertEqual(status, STATUS_OK)
            ok, reason, played = check_move(
                doc["board"], hand, board, new_hand, has_melded=False
            )
            self.assertTrue(ok, reason)
            self.assertEqual(sorted(played), sorted(move))


class TestPersistentEnvelope(unittest.TestCase):
    def fields(self):
        return dict(game_id="g", turn=1, player_id="a", you_melded=True, board=[],
                    hand=["1R"], players=[], rules={}, limits={})

    def test_turn_message_wraps_turn_doc(self):
        msg = turn_message(**self.fields())
        self.assertEqual(msg["type"], "turn")
        self.assertEqual(msg["hand"], ["1R"])
        self.assertIs(msg["you_melded"], True)
        json.loads(json.dumps(msg))  # stays valid JSON

    def test_init_and_game_over_messages(self):
        init = init_message(player_id="a", game_id="g", players=[], rules={}, limits={})
        self.assertEqual(init["type"], "init")
        go = game_over_message(game_id="g", winner="a", scores={"a": 5})
        self.assertEqual(go["type"], "game_over")
        self.assertEqual(go["scores"], {"a": 5})

    def test_parse_reply(self):
        self.assertEqual(parse_reply('{"type": "ready"}'), (MSG_READY, None))
        self.assertEqual(parse_reply('{"type": "draw"}'), (MSG_DRAW, None))
        kind, payload = parse_reply('{"type": "move", "board": [["3B","4B","5B"]], "hand": ["1K"]}')
        self.assertEqual(kind, MSG_MOVE)
        self.assertEqual(payload, ([["3B", "4B", "5B"]], ["1K"]))

    def test_parse_reply_rejects_garbage(self):
        for bad in ['{"type": "nope"}', "not json", '{"type": "move"}', "[1,2]"]:
            with self.subTest(bad=bad):
                with self.assertRaises(ProtocolError):
                    parse_reply(bad)


if __name__ == "__main__":
    unittest.main()
