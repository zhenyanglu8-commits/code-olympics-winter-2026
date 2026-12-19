#!/usr/bin/env python3
"""FenProof: a strict FEN parser and legal chess move generator.

Precision lane, Code Olympics Winter Championship 2026.

The design goal is to fail loudly and precisely on hostile input rather
than guess: every rejection names the field and the rule that was broken.
Correctness of move generation is checked against the published perft
node counts for the standard test positions (Chess Programming Wiki),
which change if any rule -- castling, en passant, promotion, pins,
check evasion -- is implemented wrong.

Standard library only. No network, no files, no paid services.
"""

from __future__ import annotations

import re
import sys

__all__ = [
    "FenError",
    "MoveError",
    "Position",
    "START_FEN",
    "parse_fen",
    "perft",
    "square_name",
]

START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

# A FEN string longer than this is not a FEN string; reject it before
# doing any work so hostile megabyte inputs cost nothing.
MAX_FEN_LENGTH = 4096
MAX_CLOCK = 100000

PIECES = "pnbrqkPNBRQK"
FILES = "abcdefgh"

# Square index convention: 0 = a1, 7 = h1, 56 = a8, 63 = h8.
# file = index % 8, rank = index // 8 (0 means rank 1).


class FenError(ValueError):
    """A FEN string broke a named rule. The message says which one."""


class MoveError(ValueError):
    """A move (UCI or SAN) is malformed or illegal in the position."""


def square_name(index: int) -> str:
    return FILES[index % 8] + str(index // 8 + 1)


def _parse_square(text: str) -> int | None:
    if len(text) == 2 and text[0] in FILES and text[1] in "12345678":
        return FILES.index(text[0]) + 8 * (int(text[1]) - 1)
    return None


class Position:
    """A chess position. Construct via parse_fen, not directly."""

    __slots__ = ("board", "turn", "castling", "ep", "halfmove", "fullmove")

    def __init__(self, board, turn, castling, ep, halfmove, fullmove):
        self.board = board          # list of 64: piece letter or None
        self.turn = turn            # 'w' or 'b'
        self.castling = castling    # frozenset subset of 'KQkq'
        self.ep = ep                # en-passant target square index or None
        self.halfmove = halfmove    # plies since pawn move or capture
        self.fullmove = fullmove    # starts at 1, increments after Black

    # -- serialisation -------------------------------------------------

    def fen(self) -> str:
        ranks = []
        for rank in range(7, -1, -1):
            row, empty = [], 0
            for file in range(8):
                piece = self.board[rank * 8 + file]
                if piece is None:
                    empty += 1
                else:
                    if empty:
                        row.append(str(empty))
                        empty = 0
                    row.append(piece)
            if empty:
                row.append(str(empty))
            ranks.append("".join(row))
        castling = "".join(c for c in "KQkq" if c in self.castling) or "-"
        ep = square_name(self.ep) if self.ep is not None else "-"
        return "%s %s %s %s %d %d" % (
            "/".join(ranks), self.turn, castling, ep,
            self.halfmove, self.fullmove)

    def board_text(self) -> str:
        lines = []
        for rank in range(7, -1, -1):
            cells = [self.board[rank * 8 + f] or "." for f in range(8)]
            lines.append("%d %s" % (rank + 1, " ".join(cells)))
        lines.append("  a b c d e f g h")
        return "\n".join(lines)

    def king_square(self, white: bool) -> int:
        return self.board.index("K" if white else "k")

    def in_check(self, white: bool) -> bool:
        return self.is_attacked(self.king_square(white), by_white=not white)

    # -- attack detection ----------------------------------------------

    def is_attacked(self, square: int, by_white: bool) -> bool:
        board = self.board
        file, rank = square % 8, square // 8

        # Pawns: a white pawn attacks from one rank below the target.
        pawn = "P" if by_white else "p"
        src_rank = rank - 1 if by_white else rank + 1
        if 0 <= src_rank < 8:
            for df in (-1, 1):
                f = file + df
                if 0 <= f < 8 and board[src_rank * 8 + f] == pawn:
                    return True

        knight = "N" if by_white else "n"
        for df, dr in ((1, 2), (2, 1), (-1, 2), (-2, 1),
                       (1, -2), (2, -1), (-1, -2), (-2, -1)):
            f, r = file + df, rank + dr
            if 0 <= f < 8 and 0 <= r < 8 and board[r * 8 + f] == knight:
                return True

        king = "K" if by_white else "k"
        for df in (-1, 0, 1):
            for dr in (-1, 0, 1):
                if df == dr == 0:
                    continue
                f, r = file + df, rank + dr
                if 0 <= f < 8 and 0 <= r < 8 and board[r * 8 + f] == king:
                    return True

        # Sliders: walk each ray until the first piece; it attacks the
        # square only if it moves along that ray for the right colour.
        rook_like = ("R", "Q") if by_white else ("r", "q")
        bishop_like = ("B", "Q") if by_white else ("b", "q")
        for directions, attackers in (
                (((1, 0), (-1, 0), (0, 1), (0, -1)), rook_like),
                (((1, 1), (1, -1), (-1, 1), (-1, -1)), bishop_like)):
            for df, dr in directions:
                f, r = file + df, rank + dr
                while 0 <= f < 8 and 0 <= r < 8:
                    piece = board[r * 8 + f]
                    if piece is not None:
                        if piece in attackers:
                            return True
                        break
                    f += df
                    r += dr
        return False


    # -- move generation ------------------------------------------------
    # A move is a tuple (from_square, to_square, promotion) where
    # promotion is None or one of 'q', 'r', 'b', 'n'.

    def pseudo_moves(self) -> list:
        """Moves that obey piece movement rules but may leave the king
        in check. Castling is the exception: its transit squares are
        checked here because the final-square filter cannot see them."""
        board = self.board
        white = self.turn == "w"
        moves = []
        for square, piece in enumerate(board):
            if piece is None or piece.isupper() != white:
                continue
            file, rank = square % 8, square // 8
            kind = piece.lower()
            if kind == "p":
                step = 8 if white else -8
                start_rank = 1 if white else 6
                promo_rank = 7 if white else 0
                one = square + step
                if board[one] is None:
                    if one // 8 == promo_rank:
                        moves += [(square, one, p) for p in "qrbn"]
                    else:
                        moves.append((square, one, None))
                        two = square + 2 * step
                        if rank == start_rank and board[two] is None:
                            moves.append((square, two, None))
                for df in (-1, 1):
                    if not 0 <= file + df < 8:
                        continue
                    target = one + df
                    victim = board[target]
                    if victim is not None and victim.isupper() != white:
                        if target // 8 == promo_rank:
                            moves += [(square, target, p) for p in "qrbn"]
                        else:
                            moves.append((square, target, None))
                    elif target == self.ep:
                        moves.append((square, target, None))
            elif kind in ("n", "k"):
                offsets = ((1, 2), (2, 1), (-1, 2), (-2, 1),
                           (1, -2), (2, -1), (-1, -2), (-2, -1)) if kind == "n" \
                    else tuple((df, dr) for df in (-1, 0, 1)
                               for dr in (-1, 0, 1) if (df, dr) != (0, 0))
                for df, dr in offsets:
                    f, r = file + df, rank + dr
                    if 0 <= f < 8 and 0 <= r < 8:
                        victim = board[r * 8 + f]
                        if victim is None or victim.isupper() != white:
                            moves.append((square, r * 8 + f, None))
                if kind == "k":
                    moves += self._castling_moves(square, white)
            else:
                directions = []
                if kind in ("r", "q"):
                    directions += [(1, 0), (-1, 0), (0, 1), (0, -1)]
                if kind in ("b", "q"):
                    directions += [(1, 1), (1, -1), (-1, 1), (-1, -1)]
                for df, dr in directions:
                    f, r = file + df, rank + dr
                    while 0 <= f < 8 and 0 <= r < 8:
                        victim = board[r * 8 + f]
                        if victim is None:
                            moves.append((square, r * 8 + f, None))
                        else:
                            if victim.isupper() != white:
                                moves.append((square, r * 8 + f, None))
                            break
                        f += df
                        r += dr
        return moves

    def _castling_moves(self, king_square: int, white: bool) -> list:
        home = 4 if white else 60
        if king_square != home or self.in_check(white):
            return []
        board = self.board
        result = []
        # (right, rook_from, rook_to, king_to, squares that must be empty,
        #  squares the king crosses that must not be attacked)
        specs = (("K", 7, 5, 6, (5, 6), (5, 6)),
                 ("Q", 0, 3, 2, (1, 2, 3), (3, 2))) if white else \
                (("k", 63, 61, 62, (61, 62), (61, 62)),
                 ("q", 56, 59, 58, (57, 58, 59), (59, 58)))
        for right, rook_from, _rook_to, king_to, empty, transit in specs:
            if right not in self.castling:
                continue
            if board[rook_from] != ("R" if white else "r"):
                continue
            if any(board[s] is not None for s in empty):
                continue
            if any(self.is_attacked(s, by_white=not white) for s in transit):
                continue
            result.append((king_square, king_to, None))
        return result

    def legal_moves(self) -> list:
        white = self.turn == "w"
        legal = []
        for move in self.pseudo_moves():
            undo = self.make(move)
            if not self.in_check(white):
                legal.append(move)
            self.unmake(undo)
        return legal

    # -- make / unmake ----------------------------------------------------

    def make(self, move):
        """Apply a pseudo-legal move; return an undo record for unmake."""
        frm, to, promotion = move
        board = self.board
        piece = board[frm]
        white = piece.isupper()
        captured_square = to
        captured = board[to]
        if piece.lower() == "p" and to == self.ep and captured is None:
            captured_square = to - 8 if white else to + 8
            captured = board[captured_square]
            board[captured_square] = None
        undo = (move, captured, captured_square, self.castling,
                self.ep, self.halfmove, self.fullmove)

        board[frm] = None
        if promotion:
            board[to] = promotion.upper() if white else promotion
        else:
            board[to] = piece
        if piece.lower() == "k" and abs(to - frm) == 2:  # castling
            rook_from, rook_to = ((7, 5) if to == 6 else (0, 3)) if white \
                else ((63, 61) if to == 62 else (56, 59))
            board[rook_to] = board[rook_from]
            board[rook_from] = None

        castling = set(self.castling)
        if piece == "K":
            castling -= {"K", "Q"}
        elif piece == "k":
            castling -= {"k", "q"}
        for square, right in ((0, "Q"), (7, "K"), (56, "q"), (63, "k")):
            if frm == square or to == square:
                castling.discard(right)
        self.castling = frozenset(castling)

        self.ep = (frm + to) // 2 if piece.lower() == "p" \
            and abs(to - frm) == 16 else None
        self.halfmove = 0 if piece.lower() == "p" or captured else self.halfmove + 1
        if not white:
            self.fullmove += 1
        self.turn = "b" if white else "w"
        return undo

    def unmake(self, undo) -> None:
        move, captured, captured_square, castling, ep, halfmove, fullmove = undo
        frm, to, promotion = move
        board = self.board
        self.turn = "b" if self.turn == "w" else "w"
        white = self.turn == "w"
        piece = board[to]
        if promotion:
            piece = "P" if white else "p"
        if piece.lower() == "k" and abs(to - frm) == 2:  # castling
            rook_from, rook_to = ((7, 5) if to == 6 else (0, 3)) if white \
                else ((63, 61) if to == 62 else (56, 59))
            board[rook_from] = board[rook_to]
            board[rook_to] = None
        board[frm] = piece
        board[to] = None
        if captured is not None:
            board[captured_square] = captured
        self.castling = castling
        self.ep = ep
        self.halfmove = halfmove
        self.fullmove = fullmove

    # -- game status ------------------------------------------------------

    def insufficient_material(self) -> bool:
        """True when no legal sequence can produce checkmate (FIDE):
        bare kings, one minor piece total, or bishops only, all on
        squares of the same colour."""
        minors = []
        for square, piece in enumerate(self.board):
            if piece is None or piece.lower() == "k":
                continue
            if piece.lower() in ("p", "r", "q"):
                return False
            minors.append((piece.lower(), (square % 8 + square // 8) % 2))
        if len(minors) <= 1:
            return True
        return all(kind == "b" for kind, _ in minors) and \
            len({colour for _, colour in minors}) == 1

    def status(self) -> dict:
        """Game state for the side to move. Repetition is not tracked
        here because it needs game history; the CLI tracks it."""
        moves = self.legal_moves()
        checked = self.in_check(self.turn == "w")
        if not moves:
            state = "checkmate" if checked else "stalemate"
        elif self.insufficient_material():
            state = "draw-insufficient-material"
        elif self.halfmove >= 150:
            state = "draw-seventyfive-move"
        elif self.halfmove >= 100:
            state = "draw-fifty-move-claimable"
        elif checked:
            state = "check"
        else:
            state = "ongoing"
        return {"state": state, "in_check": checked,
                "legal_moves": len(moves),
                "side_to_move": "white" if self.turn == "w" else "black"}


# ----------------------------------------------------------------------
# Strict FEN parsing
# ----------------------------------------------------------------------

def _fail(field: str, message: str) -> FenError:
    return FenError("%s: %s" % (field, message))


def _parse_clock(text: str, field: str, minimum: int) -> int:
    if not re.fullmatch(r"0|[1-9][0-9]*", text):
        raise _fail(field, "%r is not a plain non-negative integer "
                    "(no sign, no leading zeros)" % text)
    value = int(text)
    if value < minimum:
        raise _fail(field, "%d is below the minimum %d" % (value, minimum))
    if value > MAX_CLOCK:
        raise _fail(field, "%d exceeds the sanity cap %d" % (value, MAX_CLOCK))
    return value


def _parse_placement(text: str) -> list:
    ranks = text.split("/")
    if len(ranks) != 8:
        raise _fail("piece placement",
                    "expected 8 ranks separated by '/', got %d" % len(ranks))
    board = [None] * 64
    for i, rank_text in enumerate(ranks):
        rank = 7 - i  # FEN lists rank 8 first
        file = 0
        previous_was_digit = False
        for char in rank_text:
            if char in "12345678":
                if previous_was_digit:
                    raise _fail(
                        "piece placement",
                        "adjacent digits in rank %d are not canonical FEN; "
                        "combine them into one number" % (rank + 1))
                file += int(char)
                previous_was_digit = True
            elif char in PIECES:
                if file > 7:
                    raise _fail("piece placement",
                                "rank %d is wider than 8 squares" % (rank + 1))
                board[rank * 8 + file] = char
                file += 1
                previous_was_digit = False
            elif char in "09":
                raise _fail("piece placement",
                            "digit %r is not allowed; empty runs are 1-8" % char)
            else:
                raise _fail("piece placement",
                            "unexpected character %r in rank %d; expected a "
                            "piece letter (pnbrqkPNBRQK) or a digit 1-8"
                            % (char, rank + 1))
            if file > 8:
                raise _fail("piece placement",
                            "rank %d is wider than 8 squares" % (rank + 1))
        if file != 8:
            raise _fail("piece placement",
                        "rank %d covers %d squares, expected exactly 8"
                        % (rank + 1, file))
    return board


def _check_material(board: list) -> None:
    """Reject positions no legal game can reach, material-wise."""
    for white in (True, False):
        side = "White" if white else "Black"
        pieces = [p for p in board if p and p.isupper() == white]
        kings = pieces.count("K" if white else "k")
        if kings != 1:
            raise _fail("piece placement",
                        "%s must have exactly one king, found %d" % (side, kings))
        pawns = pieces.count("P" if white else "p")
        if pawns > 8:
            raise _fail("piece placement",
                        "%s has %d pawns; a side starts with 8" % (side, pawns))
        if len(pieces) > 16:
            raise _fail("piece placement",
                        "%s has %d pieces; a side starts with 16"
                        % (side, len(pieces)))
        # Every piece beyond the starting set must have come from a
        # promotion, and each promotion consumes one pawn.
        starting = {"q": 1, "r": 2, "b": 2, "n": 2}
        excess = 0
        for kind, initial in starting.items():
            letter = kind.upper() if white else kind
            excess += max(0, pieces.count(letter) - initial)
        if excess > 8 - pawns:
            raise _fail(
                "piece placement",
                "%s has %d promoted piece(s) beyond the starting set but "
                "only %d pawn(s) are missing to promote" % (side, excess, 8 - pawns))
    for index, piece in enumerate(board):
        if piece in ("P", "p") and index // 8 in (0, 7):
            raise _fail("piece placement",
                        "pawn on %s; pawns can never stand on rank 1 or 8"
                        % square_name(index))


def _check_castling(text: str, board: list) -> frozenset:
    if text == "-":
        return frozenset()
    if not re.fullmatch(r"K?Q?k?q?", text) or not text:
        raise _fail("castling",
                    "%r is not '-' or a duplicate-free subset of 'KQkq' "
                    "in that order" % text)
    # A castling right is only meaningful with king and rook at home.
    homes = {"K": ("K", 4, "R", 7), "Q": ("K", 4, "R", 0),
             "k": ("k", 60, "r", 63), "q": ("k", 60, "r", 56)}
    for right in text:
        king, king_sq, rook, rook_sq = homes[right]
        if board[king_sq] != king or board[rook_sq] != rook:
            raise _fail(
                "castling",
                "right %r requires %s on %s and %s on %s"
                % (right, king, square_name(king_sq), rook, square_name(rook_sq)))
    return frozenset(text)


def _check_en_passant(text: str, board: list, turn: str) -> int | None:
    if text == "-":
        return None
    square = _parse_square(text)
    if square is None:
        raise _fail("en passant", "%r is not '-' or a square like 'e6'" % text)
    # The target square sits behind a pawn that has just advanced two
    # squares: rank 6 when White is to move, rank 3 when Black is.
    expected_rank = 5 if turn == "w" else 2  # zero-based: rank 6 / rank 3
    if square // 8 != expected_rank:
        raise _fail("en passant",
                    "%r is on the wrong rank; with %s to move the target "
                    "must be on rank %d"
                    % (text, "White" if turn == "w" else "Black",
                       expected_rank + 1))
    file = square % 8
    pawn_rank = 4 if turn == "w" else 3      # where the pawn landed
    origin_rank = 6 if turn == "w" else 1    # where it started
    pawn = "p" if turn == "w" else "P"
    if board[pawn_rank * 8 + file] != pawn:
        raise _fail("en passant",
                    "no %s pawn on %s to be captured en passant"
                    % ("black" if turn == "w" else "white",
                       square_name(pawn_rank * 8 + file)))
    if board[square] is not None:
        raise _fail("en passant", "target square %s is occupied" % text)
    if board[origin_rank * 8 + file] is not None:
        raise _fail("en passant",
                    "origin square %s is occupied; the pawn cannot have "
                    "just double-stepped over it"
                    % square_name(origin_rank * 8 + file))
    return square


def parse_fen(text) -> Position:
    """Parse a FEN string strictly, or raise FenError naming the rule.

    Four, five or six fields are accepted; omitted halfmove/fullmove
    clocks default to 0 and 1. Everything else must be exact.
    """
    if not isinstance(text, str):
        raise _fail("fen", "expected a string, got %s" % type(text).__name__)
    if len(text) > MAX_FEN_LENGTH:
        raise _fail("fen", "input is %d characters; the limit is %d"
                    % (len(text), MAX_FEN_LENGTH))
    stripped = text.strip()
    if not stripped:
        raise _fail("fen", "input is empty")
    for char in stripped:
        if ord(char) > 126 or (ord(char) < 32 and char not in "\t"):
            raise _fail("fen", "non-printable or non-ASCII character %r; "
                        "FEN is plain ASCII" % char)
    fields = stripped.split()
    if len(fields) < 4 or len(fields) > 6:
        raise _fail("fen",
                    "expected 4 to 6 space-separated fields (placement, "
                    "side to move, castling, en passant[, halfmove[, "
                    "fullmove]]), got %d" % len(fields))

    board = _parse_placement(fields[0])
    _check_material(board)

    turn = fields[1]
    if turn not in ("w", "b"):
        raise _fail("side to move", "%r is not 'w' or 'b'" % turn)

    castling = _check_castling(fields[2], board)
    ep = _check_en_passant(fields[3], board, turn)
    halfmove = _parse_clock(fields[4], "halfmove clock", 0) if len(fields) > 4 else 0
    fullmove = _parse_clock(fields[5], "fullmove number", 1) if len(fields) > 5 else 1

    if ep is not None and halfmove != 0:
        raise _fail("en passant",
                    "an en-passant target means the last move was a pawn "
                    "double-step, so the halfmove clock must be 0, not %d"
                    % halfmove)

    position = Position(board, turn, castling, ep, halfmove, fullmove)

    white_king = position.king_square(True)
    black_king = position.king_square(False)
    if (abs(white_king % 8 - black_king % 8) <= 1
            and abs(white_king // 8 - black_king // 8) <= 1):
        raise _fail("piece placement", "the kings stand next to each other, "
                    "which no legal game can produce")

    # The side that just moved cannot have left its own king in check.
    waiting_white = turn == "b"
    if position.in_check(waiting_white):
        raise _fail("side to move",
                    "%s is to move but the %s king is already in check; the "
                    "previous move would have been illegal"
                    % ("White" if turn == "w" else "Black",
                       "White" if waiting_white else "Black"))
    return position


# ----------------------------------------------------------------------
# Perft: count leaf nodes of the legal-move tree. The published counts
# for the standard positions are the correctness oracle for this file.
# ----------------------------------------------------------------------

class PerftLimitError(ValueError):
    """The requested perft tree exceeds the node budget."""


def perft(position: Position, depth: int, node_limit=None) -> int:
    if isinstance(depth, bool) or not isinstance(depth, int):
        raise ValueError("depth must be an integer, got %r" % (depth,))
    if depth < 0:
        raise ValueError("depth must be non-negative, got %d" % depth)
    budget = [node_limit]

    def walk(depth: int) -> int:
        if budget[0] is not None:
            budget[0] -= 1
            if budget[0] < 0:
                raise PerftLimitError(
                    "perft tree exceeds the node budget of %d; refusing "
                    "rather than running for minutes (try a smaller depth)"
                    % node_limit)
        if depth == 0:
            return 1
        moves = position.legal_moves()
        if depth == 1:
            return len(moves)
        total = 0
        for move in moves:
            undo = position.make(move)
            try:
                total += walk(depth - 1)
            finally:
                position.unmake(undo)
        return total

    return walk(depth)


def divide(position: Position, depth: int) -> list:
    """Per-move perft counts; their sum is perft(position, depth)."""
    if isinstance(depth, bool) or not isinstance(depth, int) or depth < 1:
        raise ValueError("divide depth must be a positive integer")
    rows = []
    for move in position.legal_moves():
        undo = position.make(move)
        try:
            rows.append((move_to_uci(move), perft(position, depth - 1)))
        finally:
            position.unmake(undo)
    return sorted(rows)


def move_to_uci(move) -> str:
    frm, to, promotion = move
    return square_name(frm) + square_name(to) + (promotion or "")


def parse_uci(position: Position, text) -> tuple:
    """Resolve a UCI move ('e2e4', 'e7e8q') to a legal move or explain
    precisely why it is not one."""
    if not isinstance(text, str):
        raise MoveError("move must be a string, got %s" % type(text).__name__)
    cleaned = text.strip()
    if not re.fullmatch(r"[a-h][1-8][a-h][1-8][qrbn]?", cleaned):
        raise MoveError(
            "%r is not UCI notation; expected e.g. 'e2e4' or 'e7e8q' "
            "(lowercase files, promotion piece in qrbn)" % text)
    frm = _parse_square(cleaned[0:2])
    to = _parse_square(cleaned[2:4])
    promotion = cleaned[4] if len(cleaned) == 5 else None
    if frm == to:
        raise MoveError("%r does not move anywhere" % text)
    piece = position.board[frm]
    if piece is None:
        raise MoveError("no piece stands on %s" % cleaned[0:2])
    if piece.isupper() != (position.turn == "w"):
        raise MoveError("the piece on %s belongs to %s, but %s is to move"
                        % (cleaned[0:2],
                           "White" if piece.isupper() else "Black",
                           "White" if position.turn == "w" else "Black"))
    legal = position.legal_moves()
    for move in legal:
        if move == (frm, to, promotion):
            return move
    same_squares = [m for m in legal if m[0] == frm and m[1] == to]
    if same_squares and promotion is None:
        raise MoveError("%r reaches the last rank; name the promotion "
                        "piece, e.g. '%sq'" % (text, cleaned))
    if same_squares:
        raise MoveError("%r names a promotion piece but %s is not a "
                        "promotion move" % (text, cleaned[0:4]))
    raise MoveError("%r is not a legal move in this position "
                    "(%d legal moves available)" % (text, len(legal)))


# ----------------------------------------------------------------------
# SAN (Standard Algebraic Notation): generation and strict parsing
# ----------------------------------------------------------------------

def move_to_san(position: Position, move) -> str:
    frm, to, promotion = move
    piece = position.board[frm]
    kind = piece.lower()
    if kind == "k" and abs(to - frm) == 2:
        core = "O-O" if to % 8 == 6 else "O-O-O"
    elif kind == "p":
        capture = position.board[to] is not None or to == position.ep
        core = (FILES[frm % 8] + "x" if capture else "") + square_name(to)
        if promotion:
            core += "=" + promotion.upper()
    else:
        # Disambiguate against other pieces of the same kind that can
        # also legally reach the target square.
        rivals = [m for m in position.legal_moves()
                  if m[1] == to and m[0] != frm
                  and position.board[m[0]] == piece]
        disambiguation = ""
        if rivals:
            if all(m[0] % 8 != frm % 8 for m in rivals):
                disambiguation = FILES[frm % 8]
            elif all(m[0] // 8 != frm // 8 for m in rivals):
                disambiguation = str(frm // 8 + 1)
            else:
                disambiguation = square_name(frm)
        capture = "x" if position.board[to] is not None else ""
        core = kind.upper() + disambiguation + capture + square_name(to)
    undo = position.make(move)
    opponent_white = position.turn == "w"
    suffix = ""
    if position.in_check(opponent_white):
        suffix = "#" if not position.legal_moves() else "+"
    position.unmake(undo)
    return core + suffix


_SAN_RE = re.compile(
    r"^(O-O-O|O-O|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)([+#])?$")


def parse_san(position: Position, text) -> tuple:
    """Resolve SAN to a legal move. A missing disambiguation, a wrong
    capture marker or a wrong check/mate suffix is an error, never a
    guess; the message names the correct form."""
    if not isinstance(text, str):
        raise MoveError("move must be a string, got %s" % type(text).__name__)
    cleaned = text.strip()
    if cleaned.startswith("0-0"):
        raise MoveError("%r uses zeros; SAN castling is written with the "
                        "letter O: 'O-O' or 'O-O-O'" % text)
    match = _SAN_RE.match(cleaned)
    if not match:
        raise MoveError("%r is not SAN; expected e.g. 'Nf3', 'exd5', "
                        "'Qh5+', 'e8=Q' or 'O-O'" % text)
    core, suffix = match.group(1), match.group(2) or ""
    legal = position.legal_moves()
    san_by_move = {move: move_to_san(position, move) for move in legal}
    for move, san in san_by_move.items():
        if san.rstrip("+#") == core:
            correct_suffix = san[len(core):]
            if suffix and suffix != correct_suffix:
                raise MoveError("%r has the wrong suffix; this move is %r"
                                % (text, san))
            return move
    # No exact match: find moves the input could be a sloppy form of,
    # so the error can say whether it is ambiguous or just miswritten.
    def loose_key(san_core: str):
        """(piece kind, destination) -- what a sloppy SAN still pins down."""
        if san_core.startswith("O-O"):
            return ("castle", san_core)
        destination = re.search(r"([a-h][1-8](?:=[QRBN])?)$", san_core)
        kind = san_core[0] if san_core[0] in "KQRBN" else "P"
        return (kind, destination.group(1) if destination else san_core)
    candidates = [san for san in san_by_move.values()
                  if loose_key(san.rstrip("+#")) == loose_key(core)]
    if len(candidates) > 1:
        raise MoveError("%r is ambiguous here; it could be %s"
                        % (text, " or ".join(sorted(candidates))))
    if len(candidates) == 1:
        raise MoveError("%r is not the correct SAN here; the move is %r"
                        % (text, candidates[0]))
    raise MoveError("%r is not a legal move in this position "
                    "(%d legal moves available)" % (text, len(legal)))


# ----------------------------------------------------------------------
# Command line interface
# ----------------------------------------------------------------------

# Published perft counts (Chess Programming Wiki, "Perft Results") for
# the six standard test positions. The demo and the test suite both
# check the move generator against this table.
PERFT_SUITE = (
    ("starting position", START_FEN, (20, 400, 8902, 197281)),
    ("Kiwipete",
     "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
     (48, 2039, 97862)),
    ("position 3 (en-passant pins)",
     "8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1",
     (14, 191, 2812, 43238)),
    ("position 4 (promotions)",
     "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
     (6, 264, 9467)),
    ("position 5",
     "rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8",
     (44, 1486, 62379)),
    ("position 6",
     "r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10",
     (46, 2079, 89890)),
)

USAGE = """FenProof - strict FEN parsing and legal chess move generation

Usage:
  python3 fenproof.py validate <fen>            check a FEN, print it normalised
  python3 fenproof.py board <fen>               print an ASCII board
  python3 fenproof.py moves <fen>               list legal moves (UCI and SAN)
  python3 fenproof.py status <fen>              check / mate / stalemate / draws
  python3 fenproof.py apply <fen> <move>...     apply UCI moves, print result
  python3 fenproof.py apply --san <fen> <move>...  apply SAN moves instead
  python3 fenproof.py perft <fen> <depth>       count legal-move tree leaves
  python3 fenproof.py divide <fen> <depth>      per-move leaf counts
  python3 fenproof.py demo                      self-check against published counts

Quote the FEN so the shell passes it as one argument, or pass '-' to
read it from standard input. Exit code 0 means success, 2 means the
input was rejected (the reason is printed to stderr)."""


def _read_fen_argument(args) -> str:
    if not args:
        raise MoveError("missing FEN argument (quote it, or pass '-' "
                        "to read from standard input)")
    if args == ["-"]:
        data = sys.stdin.read(MAX_FEN_LENGTH + 1)
        return data.strip()
    return " ".join(args)


def _parse_depth(text: str, minimum: int) -> int:
    if not re.fullmatch(r"[0-9]+", text or ""):
        raise MoveError("depth %r is not a non-negative integer" % text)
    depth = int(text)
    if depth < minimum:
        raise MoveError("depth must be at least %d, got %d" % (minimum, depth))
    if depth > 5:
        raise MoveError(
            "depth %d refused: perft grows roughly 30x per level and "
            "this pure-Python generator is capped at depth 5 so a typo "
            "cannot hang the terminal" % depth)
    return depth


def _position_key(position: Position) -> str:
    return " ".join(position.fen().split()[:4])


def _cmd_apply(args) -> int:
    use_san = False
    if args and args[0] == "--san":
        use_san = True
        args = args[1:]
    if len(args) < 2:
        raise MoveError("apply needs a quoted FEN and at least one move")
    position = parse_fen(args[0])
    seen = {_position_key(position): 1}
    played = []
    for number, text in enumerate(args[1:], start=1):
        try:
            move = parse_san(position, text) if use_san \
                else parse_uci(position, text)
        except MoveError as error:
            raise MoveError("move %d (%r): %s" % (number, text, error))
        played.append(move_to_san(position, move))
        position.make(move)
        key = _position_key(position)
        seen[key] = seen.get(key, 0) + 1
    print("moves: " + " ".join(played))
    print(position.board_text())
    print("fen: " + position.fen())
    status = position.status()
    print("status: %s (%s to move, %d legal moves)"
          % (status["state"], status["side_to_move"], status["legal_moves"]))
    repeats = seen[_position_key(position)]
    if repeats >= 5:
        print("repetition: this position has occurred %d times; "
              "fivefold repetition is an automatic draw" % repeats)
    elif repeats >= 3:
        print("repetition: this position has occurred %d times; "
              "a draw may be claimed" % repeats)
    return 0


def _cmd_demo() -> int:
    print("FenProof self-check: legal-move tree leaf counts (perft)")
    print("against the published values for the standard test positions.")
    all_ok = True
    for name, fen, expected_counts in PERFT_SUITE:
        position = parse_fen(fen)
        for depth, expected in enumerate(expected_counts, start=1):
            got = perft(position, depth)
            ok = got == expected
            all_ok = all_ok and ok
            print("  %-28s depth %d: %8d  expected %8d  %s"
                  % (name, depth, got, expected, "OK" if ok else "MISMATCH"))
    print()
    print("Sample game (Fool's mate), parsed as SAN and applied:")
    position = parse_fen(START_FEN)
    for san in ("f3", "e5", "g4", "Qh4#"):
        move = parse_san(position, san)
        position.make(move)
        print("  %-5s -> %s" % (san, position.fen()))
    print(position.board_text())
    print("status: " + position.status()["state"])
    print()
    print("SELF-CHECK " + ("PASSED" if all_ok else "FAILED"))
    return 0 if all_ok else 1


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    command, args = argv[0], argv[1:]
    try:
        if command == "demo":
            if args:
                raise MoveError("demo takes no arguments")
            return _cmd_demo()
        if command == "apply":
            return _cmd_apply(args)
        if command in ("validate", "board", "moves", "status"):
            position = parse_fen(_read_fen_argument(args))
            if command == "validate":
                status = position.status()
                print(position.fen())
                print("valid: %s to move, %d legal moves, state %s"
                      % (status["side_to_move"], status["legal_moves"],
                         status["state"]))
            elif command == "board":
                print(position.board_text())
                print(position.fen())
            elif command == "moves":
                rows = sorted((move_to_uci(m), move_to_san(position, m))
                              for m in position.legal_moves())
                for uci, san in rows:
                    print("%s\t%s" % (uci, san))
                print("%d legal moves" % len(rows), file=sys.stderr)
            else:
                status = position.status()
                for key in ("state", "side_to_move", "in_check", "legal_moves"):
                    print("%s: %s" % (key, status[key]))
            return 0
        if command in ("perft", "divide"):
            if len(args) < 2:
                raise MoveError("%s needs a FEN and a depth" % command)
            depth = _parse_depth(args[-1], 0 if command == "perft" else 1)
            position = parse_fen(_read_fen_argument(args[:-1]))
            if depth == 5:
                print("warning: depth 5 can take minutes in pure Python",
                      file=sys.stderr)
            if command == "perft":
                print(perft(position, depth, node_limit=6000000))
            else:
                rows = divide(position, depth)
                for uci, count in rows:
                    print("%s: %d" % (uci, count))
                print("total: %d" % sum(c for _, c in rows))
            return 0
        raise MoveError("unknown command %r; run with --help" % command)
    except (FenError, MoveError, PerftLimitError) as error:
        print("error: %s" % error, file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
