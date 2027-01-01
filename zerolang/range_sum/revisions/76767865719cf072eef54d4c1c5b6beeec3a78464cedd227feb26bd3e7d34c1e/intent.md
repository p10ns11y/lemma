# Intent

This program reads up to 4096 bytes of stdin and prints one integer in decimal,
followed by a newline, on stdout. It exits with status 0.

Input is 0 to 4096 bytes. The program reads no more than that, allocates nothing, and
finishes within 2000 ms.

## Behavior

Replace this paragraph with what this program prints for which input, in terms
specific enough to decide edge cases.

## Non-goals

No arguments, no files, no network, and no output other than the one decimal line.

## Rulings

Empty input prints 0.
