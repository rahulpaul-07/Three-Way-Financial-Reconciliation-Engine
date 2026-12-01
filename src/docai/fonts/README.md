# Vendored fonts

These fonts let the test statements print Hindi and Bengali headers and month
names. They are not used anywhere else.

| File | Family | Version |
| --- | --- | --- |
| NotoSansDevanagari-Regular.ttf, NotoSansDevanagari-Bold.ttf | Noto Sans Devanagari | 2.007 |
| NotoSansBengali-Regular.ttf, NotoSansBengali-Bold.ttf | Noto Sans Bengali | 3.011 |

Licence: SIL Open Font License 1.1, unmodified. The licence text for each
family is in `OFL-Devanagari.txt` and `OFL-Bengali.txt`, copied from the same
upstream repositories as the fonts (https://github.com/notofonts/devanagari and
https://github.com/notofonts/bengali).

Source: the `full/ttf` builds in https://github.com/notofonts/notofonts.github.io
under `fonts/NotoSansDevanagari/` and `fonts/NotoSansBengali/`, downloaded on
2026-11-29. `SHA256SUMS` holds the hash of every file here; `tests_docai`
checks the files against it, so a swapped or corrupted font fails a test.

Both fonts also carry the basic Latin letters, digits and punctuation, so one
font prints a whole Hindi or Bengali page, English narrations included.
