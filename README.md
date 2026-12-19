# FenProof

**Discipline: Precision** — Code Olympics Winter Championship 2026.

FenProof is a strict FEN (Forsyth-Edwards Notation) parser and a fully
legal chess move generator, in one Python 3 file using only the
standard library. It is built around one rule: **never guess**. A FEN
string is either understood exactly or rejected with the field and the
rule it broke; a move is either legal or refused with the reason.
Correctness is not asserted, it is demonstrated: the move generator
reproduces the published perft leaf counts for the six standard test
positions, where a single wrong rule — castling through check, an
en-passant pin, a missed under-promotion — changes the number.

No dependencies, no network, no API keys. Python 3.10 or newer.

## See it work (one command)

```
python3 fenproof.py demo
```

This prints the perft self-check against the published counts for all
six standard positions, then plays Fool's mate from SAN and reports
checkmate. It ends with `SELF-CHECK PASSED`.

## Run the tests (one command)

```
python3 -m unittest discover -s tests -v
```

52 tests, about 20 seconds (most of it is the perft counts and the
demo). Everything is standard-library `unittest`; there is nothing to
install.

## Use it

Quote the FEN so your shell passes it as one argument, or pass `-` to
read it from standard input.

```
python3 fenproof.py validate "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
python3 fenproof.py board    "<fen>"
python3 fenproof.py moves    "<fen>"                  # legal moves, UCI and SAN
python3 fenproof.py status   "<fen>"                  # check/mate/stalemate/draws
python3 fenproof.py apply    "<fen>" e2e4 e7e5 g1f3   # UCI moves
python3 fenproof.py apply --san "<fen>" e4 e5 Nf3     # SAN moves
python3 fenproof.py perft    "<fen>" 3                # legal-move tree leaves
python3 fenproof.py divide   "<fen>" 3                # per-move leaf counts
```

Exit code 0 means success. Exit code 2 means the input was rejected;
the reason goes to stderr and there is never a traceback. Examples of
rejections, verbatim:

```
$ python3 fenproof.py validate "8/8/8/8/8/8/8/8 w - - 0 1"
error: piece placement: White must have exactly one king, found 0

$ python3 fenproof.py apply --san "4k3/8/8/8/8/8/4K3/R6R w - - 0 1" Rd1
error: move 1 ('Rd1'): 'Rd1' is ambiguous here; it could be Rad1 or Rhd1
```

As a library: `from fenproof import parse_fen, perft, parse_san,
parse_uci, move_to_san, move_to_uci`. `parse_fen` raises `FenError`;
move parsing raises `MoveError`. Both are `ValueError` subclasses with
messages written for the person who typed the input.

## Design decisions

- **Strictness over leniency.** Many parsers silently repair input.
  FenProof rejects non-canonical forms (adjacent digits like `44`,
  castling rights out of order, `+1` or `01` clocks) because in a
  notation whose whole job is to identify a position exactly, two
  spellings of one position are a bug farm. The two deliberate
  leniencies are documented: the halfmove/fullmove fields may be
  omitted (defaulting to 0 and 1, as many tools emit 4-field FEN), and
  SAN check/mate suffixes may be omitted — but if present they must be
  correct.
- **Legality, not just syntax.** A position no legal game can reach is
  rejected: kings adjacent, the side that just moved leaving its king
  in check, pawns on rank 1/8, more promoted pieces than missing
  pawns, castling rights without king and rook at home, an en-passant
  target with no pawn that could have just double-stepped.
- **Proof by published counts.** Move generation is verified against
  the Chess Programming Wiki perft table (starting position to depth
  4 = 197281 leaves; Kiwipete to depth 3 = 97862; positions 3–6
  likewise), plus seeded random playouts asserting FEN round-trips,
  SAN round-trips and exact make/unmake restoration at every ply.
- **Hostile input costs nothing.** Inputs over 4096 characters are
  refused before parsing; non-ASCII and control characters are named;
  perft depth is capped at 5 with a node budget, so a typo refuses
  cleanly instead of hanging the terminal. The test suite includes
  3000 seeded mutations of valid FENs asserting the parser only ever
  raises `FenError`.
- **One file, readable.** `fenproof.py` is the whole program; tests
  live in `tests/`. The board is a 64-element list, moves are
  `(from, to, promotion)` tuples, and legality is pseudo-legal
  generation plus a king-safety filter, with castling transit squares
  checked explicitly because the filter cannot see them.

## Edge cases covered (each has a test)

FEN: empty/whitespace/huge/non-ASCII/control-character input, wrong
field count, wrong rank count, narrow/wide ranks, adjacent digits,
digits 0 and 9, unknown piece letters, missing/duplicate kings,
adjacent kings, pawns on the back ranks, 9 pawns, 17 pieces, excess
promoted material, side-not-to-move in check, bad side-to-move,
castling duplicates/order/unknown letters, castling rights without
the rook or king at home, en-passant on the wrong rank / with no pawn
/ occupied target / occupied origin / non-zero halfmove clock, signed
or zero-padded or absurd clocks.

Moves: castling through, out of and into check; castling blocked;
rights lost by king move, rook move and rook capture; en-passant
capture and the en-passant pin; all four promotions including capture
promotions; pinned pieces; double check; checkmate, stalemate,
insufficient material (including same-colour bishops), fifty-move and
seventy-five-move rules; repetition counting in `apply`. UCI and SAN
parsing reject wrong colour, empty origin, missing or spurious
promotion piece, ambiguous SAN, wrong capture markers, wrong
check/mate suffixes and `0-0` with zeros — each message naming the
correct form where one exists.

## Not covered, deliberately

- **Chess960 / Shredder-FEN** castling notation is rejected, not
  interpreted. Standard chess only.
- **PGN** files, comments and annotations: `apply` takes a bare move
  list. Draw offers, resignations and clock times are out of scope.
- **Repetition** needs game history, so `Position.status()` does not
  report it; the `apply` command tracks it across the moves it plays
  and reports threefold/fivefold occurrences.
- **Search and evaluation**: this is a rules core, not an engine. It
  will not suggest a move.
- Perft beyond depth 5 / the node budget is refused (see above); the
  published counts it checks against are the ones in `PERFT_SUITE`.

## AI tools

Built with an AI coding assistant during the 72-hour window: the
assistant wrote the code and tests, ran them, and fixed what they
caught; the commit history shows the build in stages. Every rule
implemented is standard chess law and FEN as documented by FIDE and
the Chess Programming Wiki perft table; no third-party code is
included.
