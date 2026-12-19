"""FenProof test suite. Run from the repository root:

    python3 -m unittest discover -s tests -v

The move generator is checked against the published perft counts for
the six standard test positions; the parser is checked against a table
of hostile inputs, each of which must be rejected for the named reason.
"""

import random
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fenproof import (  # noqa: E402
    PERFT_SUITE,
    START_FEN,
    FenError,
    MoveError,
    divide,
    move_to_san,
    move_to_uci,
    parse_fen,
    parse_san,
    parse_uci,
    perft,
)

ROOT = Path(__file__).resolve().parent.parent


def legal_uci(fen):
    return sorted(move_to_uci(m) for m in parse_fen(fen).legal_moves())


class TestFenAccepts(unittest.TestCase):
    def test_start_position_round_trips(self):
        self.assertEqual(parse_fen(START_FEN).fen(), START_FEN)

    def test_omitted_clocks_default(self):
        four = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq -"
        self.assertEqual(parse_fen(four).fen(), START_FEN)
        five = four + " 7"
        self.assertTrue(parse_fen(five).fen().endswith(" 7 1"))

    def test_surrounding_and_inner_whitespace(self):
        messy = "  " + START_FEN.replace(" ", " \t ") + "\n"
        self.assertEqual(parse_fen(messy).fen(), START_FEN)

    def test_castling_subset_and_order_normalised(self):
        fen = "r3k2r/8/8/8/8/8/8/R3K2R w Kq - 0 1"
        self.assertEqual(parse_fen(fen).fen(), fen)

    def test_valid_en_passant(self):
        fen = ("rnbqkbnr/ppp1pppp/8/3pP3/8/8/PPPP1PPP/RNBQKBNR "
               "w KQkq d6 0 3")
        self.assertEqual(parse_fen(fen).fen(), fen)

    def test_en_passant_without_possible_capturer_is_still_fen(self):
        # FEN records the target after every double step, even when no
        # enemy pawn stands next to the pawn that moved.
        fen = "4k3/8/8/3p4/8/8/8/4K3 w - d6 0 1"
        self.assertEqual(parse_fen(fen).fen(), fen)

    def test_promoted_material_with_missing_pawns(self):
        # Two queens are fine once a pawn is gone to promote.
        fen = "4k3/8/8/8/8/8/1PPPPPPP/Q3K2Q w - - 0 1"
        self.assertEqual(parse_fen(fen).fen(), fen)

    def test_side_to_move_in_check_is_legal(self):
        fen = "4k3/8/8/8/8/8/4Q3/4K3 b - - 0 1"
        position = parse_fen(fen)
        self.assertTrue(position.in_check(False))
        self.assertEqual(position.status()["state"], "check")

    def test_double_check_is_legal(self):
        # Re8+ and Bb4+ at once; White to move must move the king.
        fen = "k3r3/8/8/8/1b6/8/8/4K2R w - - 0 1"
        self.assertEqual(parse_fen(fen).fen(), fen)

    def test_bare_kings(self):
        fen = "4k3/8/8/8/8/8/8/4K3 w - - 0 1"
        self.assertEqual(parse_fen(fen).status()["state"],
                         "draw-insufficient-material")


class TestFenRejects(unittest.TestCase):
    """Each hostile input must fail, and for the stated reason."""

    CASES = [
        ("", "empty"),
        ("   \n\t ", "empty"),
        ("hello", "fields"),
        ("8/8/8/8/8/8/8/4K2k w -", "fields"),               # 3 fields
        (START_FEN + " extra", "fields"),                   # 7 fields
        ("8/8/8/8/8/8/4K2k w - - 0 1", "8 ranks"),          # 7 ranks
        ("8/8/8/8/8/8/8/8/4K2k w - - 0 1", "8 ranks"),      # 9 ranks
        ("7/8/8/8/8/8/8/4K2k w - - 0 1", "exactly 8"),      # narrow rank
        ("8P/8/8/8/8/8/8/4K2k w - - 0 1", "wider"),         # wide rank
        ("44/8/8/8/8/8/8/4K2k w - - 0 1", "adjacent digits"),
        ("8/8/8/8/8/8/8/4K02k w - - 0 1", "digit '0'"),
        ("9/8/8/8/8/8/8/4K2k w - - 0 1", "digit '9'"),
        ("8/8/8/8/8/8/8/4K2x w - - 0 1", "unexpected character"),
        ("8/8/8/8/8/8/8/8 w - - 0 1", "exactly one king"),
        ("4k3/8/8/8/8/8/8/3KK3 w - - 0 1", "exactly one king"),
        ("P3k3/8/8/8/8/8/8/4K3 w - - 0 1", "rank 1 or 8"),
        ("4k3/8/8/8/8/8/8/4K2P w - - 0 1", "rank 1 or 8"),
        ("4k3/pppppppp/p7/8/8/8/8/4K3 w - - 0 1", "9 pawns"),
        ("4k3/8/8/8/8/Q7/PPPPPPPP/RNBQKBNR w - - 0 1", "17 pieces"),
        ("4k3/8/8/8/8/8/PPPPPPPP/Q3K2Q w - - 0 1", "promoted"),
        ("8/8/8/8/8/8/4k3/4K3 w - - 0 1", "next to each other"),
        ("4k3/8/8/8/8/8/4Q3/4K3 w - - 0 1", "Black king is already in check"),
        (START_FEN.replace(" w ", " W "), "side to move"),
        (START_FEN.replace(" w ", " white "), "side to move"),
        (START_FEN.replace("KQkq", "QKkq"), "castling"),    # wrong order
        (START_FEN.replace("KQkq", "KKQkq"), "castling"),   # duplicate
        (START_FEN.replace("KQkq", "KXkq"), "castling"),    # bad letter
        (START_FEN.replace("KQkq", "--"), "castling"),
        ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBN1 w KQkq - 0 1",
         "requires K on e1 and R on h1"),
        ("1nbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
         "requires k on e8 and r on a8"),
        ("4k3/8/8/4P3/8/8/8/4K3 w - d6 0 1", "no black pawn"),
        ("4k3/8/3n4/3pP3/8/8/8/4K3 w - d6 0 1", "occupied"),
        ("4k3/3p4/8/3pP3/8/8/8/4K3 w - d6 0 1", "origin square"),
        ("4k3/8/8/3pP3/8/8/8/4K3 b - d6 0 1", "wrong rank"),
        ("4k3/8/8/3pP3/8/8/8/4K3 w - d5 0 1", "wrong rank"),
        ("4k3/8/8/3pP3/8/8/8/4K3 w - i6 0 1", "en passant"),
        ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 5 1", "halfmove clock must be 0"),
        (START_FEN.replace(" 0 1", " -1 1"), "halfmove clock"),
        (START_FEN.replace(" 0 1", " +1 1"), "halfmove clock"),
        (START_FEN.replace(" 0 1", " 01 1"), "halfmove clock"),
        (START_FEN.replace(" 0 1", " 1.5 1"), "halfmove clock"),
        (START_FEN.replace(" 0 1", " 100001 1"), "sanity cap"),
        (START_FEN.replace(" 0 1", " 0 0"), "fullmove number"),
        (START_FEN.replace(" 0 1", " 0 01"), "fullmove number"),
        (START_FEN.replace(" 0 1", " 0 -3"), "fullmove number"),
        ("é" + START_FEN, "non-ASCII"),
        (START_FEN + "\x00", "non-printable"),
    ]

    def test_rejection_table(self):
        for fen, reason in self.CASES:
            with self.subTest(fen=fen):
                with self.assertRaises(FenError) as caught:
                    parse_fen(fen)
                self.assertIn(reason, str(caught.exception))

    def test_non_string_input(self):
        for bad in (None, 42, 3.5, b"8/8/8/8/8/8/8/4K2k w - -", ["w"]):
            with self.subTest(bad=bad):
                with self.assertRaises(FenError):
                    parse_fen(bad)

    def test_huge_input_rejected_before_parsing(self):
        with self.assertRaises(FenError) as caught:
            parse_fen("8/" * 100000)
        self.assertIn("limit", str(caught.exception))


class TestPerft(unittest.TestCase):
    def test_published_counts(self):
        for name, fen, counts in PERFT_SUITE:
            position = parse_fen(fen)
            for depth, expected in enumerate(counts, start=1):
                with self.subTest(position=name, depth=depth):
                    self.assertEqual(perft(position, depth), expected)
                    # make/unmake must restore the position exactly
                    self.assertEqual(position.fen(), fen)

    def test_perft_zero_is_one(self):
        self.assertEqual(perft(parse_fen(START_FEN), 0), 1)

    def test_perft_rejects_bad_depth(self):
        position = parse_fen(START_FEN)
        for bad in (-1, 1.5, "3", True, None):
            with self.subTest(depth=bad):
                with self.assertRaises(ValueError):
                    perft(position, bad)

    def test_divide_sums_to_perft_and_matches_known_rows(self):
        position = parse_fen(START_FEN)
        rows = dict(divide(position, 3))
        self.assertEqual(sum(rows.values()), 8902)
        self.assertEqual(rows["e2e4"], 600)   # published divide value
        self.assertEqual(rows["d2d4"], 560)
        self.assertEqual(rows["g1f3"], 440)


class TestSpecialMoves(unittest.TestCase):
    def test_castling_through_check_forbidden(self):
        # Black rook on f2 covers f1, so O-O is illegal but O-O-O is not.
        moves = legal_uci("r3k2r/8/8/8/8/8/5r2/R3K2R w KQkq - 0 1")
        self.assertNotIn("e1g1", moves)
        self.assertIn("e1c1", moves)

    def test_castling_out_of_check_forbidden(self):
        moves = legal_uci("r3k2r/8/8/8/8/8/4r3/R3K2R w KQkq - 0 1")
        self.assertNotIn("e1g1", moves)
        self.assertNotIn("e1c1", moves)

    def test_castling_into_check_forbidden(self):
        moves = legal_uci("r3k2r/8/8/8/8/8/6r1/R3K2R w KQkq - 0 1")
        self.assertNotIn("e1g1", moves)
        self.assertIn("e1c1", moves)

    def test_castling_blocked_by_piece(self):
        moves = legal_uci("r3k2r/8/8/8/8/8/8/RN2K2R w KQkq - 0 1")
        self.assertNotIn("e1c1", moves)
        self.assertIn("e1g1", moves)

    def test_castling_rights_lost_by_rook_move_and_capture(self):
        position = parse_fen("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1")
        position.make(parse_uci(position, "a1a8"))  # rook moves, captures rook
        self.assertEqual(position.fen().split()[2], "Kk")

    def test_castling_rights_lost_by_king_move(self):
        position = parse_fen(START_FEN)
        for uci in ("e2e4", "e7e5", "e1e2"):
            position.make(parse_uci(position, uci))
        self.assertEqual(position.fen().split()[2], "kq")

    def test_en_passant_capture_removes_the_right_pawn(self):
        position = parse_fen(
            "rnbqkbnr/ppp1pppp/8/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 3")
        position.make(parse_uci(position, "e5d6"))
        self.assertEqual(
            position.fen(),
            "rnbqkbnr/ppp1pppp/3P4/8/8/8/PPPP1PPP/RNBQKBNR b KQkq - 0 3")

    def test_en_passant_pin_is_illegal(self):
        # bxc6 e.p. removes both pawns from rank 5 and exposes Ka5 to Rh5.
        moves = legal_uci("8/8/8/KPp4r/8/8/8/7k w - c6 0 1")
        self.assertNotIn("b5c6", moves)
        self.assertIn("b5b6", moves)

    def test_promotion_offers_all_four_pieces(self):
        moves = legal_uci("1r2k3/P7/8/8/8/8/8/4K3 w - - 0 1")
        for uci in ("a7a8q", "a7a8r", "a7a8b", "a7a8n",
                    "a7b8q", "a7b8r", "a7b8b", "a7b8n"):
            self.assertIn(uci, moves)

    def test_pinned_knight_cannot_move(self):
        moves = legal_uci("4k3/8/8/8/4r3/8/4N3/4K3 w - - 0 1")
        self.assertFalse(any(m.startswith("e2") for m in moves))

    def test_double_check_only_king_moves(self):
        position = parse_fen("k3r3/8/8/8/1b6/8/8/4K2R w - - 0 1")
        moves = [move_to_uci(m) for m in position.legal_moves()]
        self.assertTrue(all(m.startswith("e1") for m in moves), moves)


class TestStatus(unittest.TestCase):
    def test_checkmate(self):
        position = parse_fen(START_FEN)
        for san in ("f3", "e5", "g4", "Qh4#"):
            position.make(parse_san(position, san))
        self.assertEqual(position.status()["state"], "checkmate")

    def test_stalemate(self):
        position = parse_fen("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
        self.assertEqual(position.status()["state"], "stalemate")

    def test_insufficient_material_variants(self):
        cases = [
            ("4k3/8/8/8/8/8/8/4K2N w - - 0 1", True),    # K+N vs K
            ("4k3/8/8/8/8/8/8/4K1B1 w - - 0 1", True),    # K+B vs K
            ("5b2/8/8/8/8/8/8/2B1K2k w - - 0 1", True),   # bishops, same colour
            ("4b3/8/8/8/8/8/8/2B1K2k w - - 0 1", False),  # bishops, opposite
            ("4k3/8/8/8/8/8/8/4K1BN w - - 0 1", False),   # K+B+N can mate
            ("4k3/8/8/8/8/8/7P/4K3 w - - 0 1", False),    # a pawn can promote
        ]
        for fen, expected in cases:
            with self.subTest(fen=fen):
                self.assertEqual(parse_fen(fen).insufficient_material(), expected)

    def test_fifty_and_seventyfive_move_rules(self):
        base = "4k3/8/8/8/8/8/8/4K2R w - - %d 60"
        self.assertEqual(parse_fen(base % 99).status()["state"], "ongoing")
        self.assertEqual(parse_fen(base % 100).status()["state"],
                         "draw-fifty-move-claimable")
        self.assertEqual(parse_fen(base % 150).status()["state"],
                         "draw-seventyfive-move")


class TestUciParsing(unittest.TestCase):
    def setUp(self):
        self.position = parse_fen(START_FEN)

    def test_valid_moves(self):
        self.assertEqual(move_to_uci(parse_uci(self.position, "e2e4")), "e2e4")
        self.assertEqual(move_to_uci(parse_uci(self.position, " g1f3 ")), "g1f3")

    def test_rejections_name_the_problem(self):
        cases = [
            ("", "not UCI"), ("e4", "not UCI"), ("E2E4", "not UCI"),
            ("e2e9", "not UCI"), ("i2e4", "not UCI"), ("e2e4x", "not UCI"),
            ("e2e2", "does not move"), ("e3e4", "no piece"),
            ("e7e5", "belongs to Black"), ("e2e5", "not a legal move"),
            ("e1g1", "not a legal move"),  # pieces in the way
        ]
        for text, reason in cases:
            with self.subTest(text=text):
                with self.assertRaises(MoveError) as caught:
                    parse_uci(self.position, text)
                self.assertIn(reason, str(caught.exception))

    def test_promotion_piece_required_and_forbidden(self):
        position = parse_fen("4k3/P7/8/8/8/8/8/4K3 w - - 0 1")
        with self.assertRaises(MoveError) as caught:
            parse_uci(position, "a7a8")
        self.assertIn("promotion", str(caught.exception))
        with self.assertRaises(MoveError) as caught:
            parse_uci(self.position, "e2e4q")
        self.assertIn("not a promotion", str(caught.exception))


class TestSan(unittest.TestCase):
    def test_generation_basics(self):
        position = parse_fen(START_FEN)
        sans = sorted(move_to_san(position, m) for m in position.legal_moves())
        self.assertIn("e4", sans)
        self.assertIn("Nf3", sans)
        self.assertEqual(len(sans), 20)

    def test_disambiguation_by_file_rank_and_both(self):
        by_file = parse_fen("4k3/8/8/8/8/8/4K3/R6R w - - 0 1")
        sans = {move_to_san(by_file, m) for m in by_file.legal_moves()}
        self.assertTrue({"Rad1", "Rhd1"} <= sans)
        by_rank = parse_fen("4k3/8/8/R7/8/8/8/R3K3 w - - 0 1")
        sans = {move_to_san(by_rank, m) for m in by_rank.legal_moves()}
        self.assertTrue({"R1a3", "R5a3"} <= sans)
        both = parse_fen("6k1/8/8/Q7/8/8/8/Q3QK2 w - - 0 1")
        sans = {move_to_san(both, m) for m in both.legal_moves()}
        self.assertIn("Qa1e5", sans)

    def test_check_and_mate_suffixes(self):
        position = parse_fen(START_FEN)
        for san in ("f3", "e5", "g4"):
            position.make(parse_san(position, san))
        move = parse_san(position, "Qh4#")
        self.assertEqual(move_to_san(position, move), "Qh4#")
        with self.assertRaises(MoveError) as caught:
            parse_san(position, "Qh4+")
        self.assertIn("wrong suffix", str(caught.exception))
        # Omitting the suffix entirely is accepted.
        self.assertEqual(parse_san(position, "Qh4"), move)

    def test_ambiguous_san_is_rejected_with_candidates(self):
        position = parse_fen("4k3/8/8/8/8/8/4K3/R6R w - - 0 1")
        with self.assertRaises(MoveError) as caught:
            parse_san(position, "Rd1")
        message = str(caught.exception)
        self.assertIn("ambiguous", message)
        self.assertIn("Rad1", message)
        self.assertIn("Rhd1", message)

    def test_sloppy_san_names_the_correct_form(self):
        position = parse_fen(
            "rnbqkbnr/ppp1pppp/8/3pP3/8/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 3")
        with self.assertRaises(MoveError) as caught:
            parse_san(position, "ed6")       # missing capture marker
        self.assertIn("exd6", str(caught.exception))
        with self.assertRaises(MoveError) as caught:
            parse_san(parse_fen(START_FEN), "0-0")
        self.assertIn("letter O", str(caught.exception))
        promo = parse_fen("4k3/P7/8/8/8/8/8/4K3 w - - 0 1")
        with self.assertRaises(MoveError):
            parse_san(promo, "a8Q")          # missing '='


class TestProperties(unittest.TestCase):
    """Seeded random playouts: invariants must hold at every ply."""

    def test_random_playouts(self):
        rng = random.Random(20261219)
        for _game in range(12):
            position = parse_fen(START_FEN)
            for _ply in range(80):
                fen = position.fen()
                self.assertEqual(parse_fen(fen).fen(), fen)
                moves = position.legal_moves()
                if not moves:
                    break
                for move in moves:
                    # make/unmake must restore the position exactly.
                    undo = position.make(move)
                    position.unmake(undo)
                    self.assertEqual(position.fen(), fen)
                chosen = rng.choice(moves)
                # SAN must round-trip for the move actually played.
                self.assertEqual(
                    parse_san(position, move_to_san(position, chosen)), chosen)
                position.make(chosen)


    def test_san_round_trips_for_every_legal_move_in_rich_positions(self):
        for _name, fen, _counts in PERFT_SUITE:
            position = parse_fen(fen)
            for move in position.legal_moves():
                self.assertEqual(
                    parse_san(position, move_to_san(position, move)), move)


    def test_parser_never_crashes_on_mutated_input(self):
        # Thousands of seeded mutations of valid FENs: every outcome is
        # either a valid position or a FenError, never another exception.
        rng = random.Random(7)
        alphabet = "pnbrqkPNBRQK12345678/wbKQkq- abcdefgh09xX\x00é"
        seeds = [fen for _name, fen, _counts in PERFT_SUITE]
        for _ in range(3000):
            chars = list(rng.choice(seeds))
            for _ in range(rng.randint(1, 4)):
                action = rng.random()
                index = rng.randrange(len(chars))
                if action < 0.5:
                    chars[index] = rng.choice(alphabet)
                elif action < 0.75:
                    chars.insert(index, rng.choice(alphabet))
                else:
                    del chars[index]
            try:
                parse_fen("".join(chars))
            except FenError:
                pass

    def test_perft_node_budget_refuses_and_restores(self):
        from fenproof import PerftLimitError
        position = parse_fen(START_FEN)
        with self.assertRaises(PerftLimitError):
            perft(position, 5, node_limit=1000)
        self.assertEqual(position.fen(), START_FEN)


class TestCli(unittest.TestCase):
    def run_cli(self, *args, stdin=None):
        return subprocess.run(
            [sys.executable, str(ROOT / "fenproof.py"), *args],
            capture_output=True, text=True, input=stdin, timeout=120)

    def test_validate_ok_and_bad(self):
        ok = self.run_cli("validate", START_FEN)
        self.assertEqual(ok.returncode, 0)
        self.assertIn("20 legal moves", ok.stdout)
        bad = self.run_cli("validate", "not a fen")
        self.assertEqual(bad.returncode, 2)
        self.assertIn("error:", bad.stderr)
        self.assertNotIn("Traceback", bad.stderr)

    def test_moves_and_status(self):
        moves = self.run_cli("moves", START_FEN)
        self.assertEqual(moves.returncode, 0)
        self.assertIn("e2e4\te4", moves.stdout)
        status = self.run_cli("status", "7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
        self.assertIn("state: stalemate", status.stdout)

    def test_apply_san_game_to_mate(self):
        result = self.run_cli("apply", "--san", START_FEN,
                              "f3", "e5", "g4", "Qh4#")
        self.assertEqual(result.returncode, 0)
        self.assertIn("status: checkmate", result.stdout)

    def test_apply_illegal_move_reports_its_number(self):
        result = self.run_cli("apply", START_FEN, "e2e4", "e7e5", "e4e6")
        self.assertEqual(result.returncode, 2)
        self.assertIn("move 3", result.stderr)

    def test_perft_and_depth_cap(self):
        result = self.run_cli("perft", START_FEN, "3")
        self.assertEqual(result.stdout.strip(), "8902")
        for bad_depth in ("6", "99", "-1", "three", "3.0"):
            with self.subTest(depth=bad_depth):
                result = self.run_cli("perft", START_FEN, bad_depth)
                self.assertEqual(result.returncode, 2)
                self.assertIn("error:", result.stderr)

    def test_fen_from_stdin(self):
        result = self.run_cli("validate", "-", stdin=START_FEN + "\n")
        self.assertEqual(result.returncode, 0)

    def test_unknown_command_and_no_args(self):
        self.assertEqual(self.run_cli("frobnicate").returncode, 2)
        self.assertEqual(self.run_cli().returncode, 2)
        self.assertEqual(self.run_cli("--help").returncode, 0)

    def test_demo_self_check_passes(self):
        result = self.run_cli("demo")
        self.assertEqual(result.returncode, 0)
        self.assertIn("SELF-CHECK PASSED", result.stdout)


if __name__ == "__main__":
    unittest.main()
