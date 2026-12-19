# FenProof

**Discipline: Precision** — Code Olympics Winter Championship 2026.

A strict FEN (Forsyth-Edwards Notation) parser and fully legal chess
move generator in pure Python 3 standard library. It either understands
a position exactly or rejects it with the field and rule that failed;
it never guesses. Move-generation correctness is proven against the
published perft node counts for the standard test positions, where a
single wrong rule (castling through check, an en-passant pin, a missed
under-promotion) changes the number.

Work in progress during the build window; see the commit history.
