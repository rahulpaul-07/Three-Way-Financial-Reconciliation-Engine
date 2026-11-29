"""
The statement renderer: what a page prints, in all three languages. Everything
here is offline; it needs fpdf2, uharfbuzz and pypdfium2 (requirements-docai.txt).
"""

from __future__ import annotations

import hashlib
import sys
import unicodedata
from datetime import date
from pathlib import Path

import pytest

pytest.importorskip("fpdf")
pytest.importorskip("uharfbuzz")
pdfium = pytest.importorskip("pypdfium2")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from fontTools.ttLib import TTFont  # noqa: E402
from PIL import ImageChops  # noqa: E402

from docai import render  # noqa: E402
from docai.degrade import rasterise  # noqa: E402
from docai.render import (  # noqa: E402
    FONT_DIR,
    LANGUAGES,
    LOCALES,
    format_date,
    format_inr,
    printed_row,
    render_statement,
    statement_pdf,
)
from matcher import BankRow  # noqa: E402

THREE_ROWS = [(1_085_946, None, 0), (None, 562_900, 0), (719_324, None, 0)]
OPENING = 25_000_000


def text_layer(pdf: bytes) -> str:
    document = pdfium.PdfDocument(pdf)
    try:
        return " ".join(document[0].get_textpage().get_text_range().split())
    finally:
        document.close()


# --- dates and amounts ------------------------------------------------------

def test_english_dates_are_day_month_year():
    assert format_date(date(2026, 8, 5), LOCALES["en"]) == "05/08/2026"


@pytest.mark.parametrize("code, month", [("hi", "अगस्त"), ("bn", "আগস্ট")])
def test_localised_dates_name_the_month_and_keep_ascii_digits(code, month):
    assert format_date(date(2026, 8, 11), LOCALES[code]) == f"11 {month} 2026"
    assert format_date(date(2026, 8, 5), LOCALES[code]) == f"05 {month} 2026"


@pytest.mark.parametrize("code", ["hi", "bn"])
def test_all_twelve_months_are_distinct_normalised_and_digit_free(code):
    months = LOCALES[code].months
    assert months is not None and len(months) == 12 and len(set(months)) == 12
    for month in months:
        assert unicodedata.normalize("NFC", month) == month
        assert not any(unicodedata.category(c) == "Nd" for c in month)
    printed = [format_date(date(2026, m, 1), LOCALES[code]) for m in range(1, 13)]
    assert len(set(printed)) == 12


def test_amounts_use_indian_grouping():
    assert [format_inr(p) for p in (5, 100_000, 25_000_000, 123_456_789)] == \
        ["0.05", "1,000.00", "2,50,000.00", "12,34,567.89"]
    with pytest.raises(ValueError):
        format_inr(-1)


@pytest.mark.parametrize("code", LANGUAGES)
def test_locale_strings_are_complete_normalised_and_ascii_numeric(code):
    loc = LOCALES[code]
    assert len(loc.headers) == 7
    assert "{start}" in loc.period and "{end}" in loc.period
    assert "{amount}" in loc.opening and "{amount}" in loc.closing
    for text in (loc.title, loc.account, loc.period, loc.opening, loc.closing, *loc.headers,
                 *(loc.months or ())):
        assert unicodedata.normalize("NFC", text) == text
        assert not any(unicodedata.category(c) == "Nd" and not c.isascii() for c in text)


# --- the row cells, shared with the answer key ------------------------------

def test_printed_row_gives_seven_cells_and_leaves_empty_ones_blank(make_rows):
    rows = make_rows(OPENING, THREE_ROWS)
    loc = LOCALES["en"]
    assert printed_row(1, rows[0], loc) == (
        "1", "11/08/2026", rows[0].description, "RZP000000001", "", "10,859.46", "2,60,859.46")
    assert printed_row(2, rows[1], loc) == (
        "2", "12/08/2026", rows[1].description, "", "5,629.00", "", "2,55,230.46")


# --- fonts ------------------------------------------------------------------

def test_vendored_fonts_match_their_recorded_checksums():
    recorded = dict(line.split("  ")[::-1] for line in
                    (FONT_DIR / "SHA256SUMS").read_text(encoding="utf-8").splitlines())
    assert len(recorded) == 4
    for name, digest in recorded.items():
        assert hashlib.sha256((FONT_DIR / name).read_bytes()).hexdigest() == digest, name


@pytest.mark.parametrize("code", ["hi", "bn"])
def test_the_font_covers_every_character_a_page_prints(code):
    loc = LOCALES[code]
    wanted = {chr(c) for c in range(0x20, 0x7F)}
    for text in (loc.title, loc.account, loc.period, loc.opening, loc.closing, *loc.headers,
                 *loc.months):
        wanted.update(text)
    for suffix in ("Regular", "Bold"):
        cmap = TTFont(FONT_DIR / f"{loc.font}-{suffix}.ttf").getBestCmap()
        missing = [c for c in wanted if ord(c) not in cmap]
        assert not missing, f"{loc.font}-{suffix} lacks {missing}"


# --- the page ---------------------------------------------------------------

@pytest.mark.parametrize("code", LANGUAGES)
def test_each_language_renders_one_inked_page(code, make_rows):
    pdf = statement_pdf(make_rows(OPENING, THREE_ROWS), code, opening_paise=OPENING)
    document = pdfium.PdfDocument(pdf)
    assert len(document) == 1
    darkest = rasterise(pdf).getextrema()[0]
    assert darkest < 100          # there is ink on the page
    document.close()


def test_english_text_layer_holds_every_printed_row_in_order(make_rows):
    rows = make_rows(OPENING, THREE_ROWS)
    text = text_layer(statement_pdf(rows, "en", opening_paise=OPENING))
    loc = LOCALES["en"]
    for serial, row in enumerate(rows, start=1):
        # Whole rows, so a serial that starts at 0 or a cell in the wrong column is caught.
        assert " ".join(c for c in printed_row(serial, row, loc) if c) in text
    assert "Opening Balance: INR 2,50,000.00" in text
    assert "Closing Balance: INR 2,62,423.70" in text


def test_the_printed_opening_balance_is_the_one_given_even_when_row_one_does_not_chain_from_it(
        make_rows):
    # A line is missing before row 1. The page must still show the account's real opening
    # balance; worked back from row 1 (2,55,000.00) the missing line would not show.
    rows = make_rows(OPENING, [(1_085_946, None, 500_000)])
    given = text_layer(statement_pdf(rows, "en", opening_paise=OPENING))
    assert "Opening Balance: INR 2,50,000.00" in given
    assert "2,55,000.00" not in given
    other = text_layer(statement_pdf(rows, "en", opening_paise=24_000_000))
    assert "Opening Balance: INR 2,40,000.00" in other


def test_the_opening_balance_cannot_be_left_out(make_rows, tmp_path):
    rows = make_rows(OPENING, THREE_ROWS)
    with pytest.raises(TypeError, match="opening_paise"):
        statement_pdf(rows, "en")                      # type: ignore[call-arg]
    with pytest.raises(TypeError, match="opening_paise"):
        render_statement(rows, tmp_path / "x.pdf")     # type: ignore[call-arg]
    assert not (tmp_path / "x.pdf").exists()


@pytest.mark.parametrize("code", LANGUAGES)
def test_the_same_rows_give_the_same_bytes(code, make_rows):
    rows = make_rows(OPENING, THREE_ROWS)
    assert statement_pdf(rows, code, opening_paise=OPENING) == \
        statement_pdf(rows, code, opening_paise=OPENING)


def test_indic_text_is_shaped(make_rows, monkeypatch):
    rows = make_rows(OPENING, THREE_ROWS)
    shaped = rasterise(statement_pdf(rows, "hi", opening_paise=OPENING))

    def register_without_shaping(pdf, family):
        for style, suffix in (("", "Regular"), ("B", "Bold")):
            pdf.add_font(family, style, str(FONT_DIR / f"{family}-{suffix}.ttf"))

    monkeypatch.setattr(render, "_register_font", register_without_shaping)
    unshaped = rasterise(statement_pdf(rows, "hi", opening_paise=OPENING))
    assert ImageChops.difference(shaped, unshaped).getbbox() is not None


def test_bad_input_is_refused(make_rows):
    rows = make_rows(OPENING, THREE_ROWS)
    with pytest.raises(ValueError, match="at least one row"):
        statement_pdf([], "en", opening_paise=OPENING)
    with pytest.raises(ValueError, match="unknown language"):
        statement_pdf(rows, "fr", opening_paise=OPENING)
    with pytest.raises(ValueError):
        statement_pdf(rows, "en", opening_paise=-1)


@pytest.mark.parametrize("code", LANGUAGES)
def test_a_cell_too_wide_for_its_column_is_refused(code, make_rows):
    # A wrapped cell would split one transaction over two printed lines.
    row = make_rows(OPENING, THREE_ROWS)[0]
    wide = BankRow(row.bank_txn_id, row.value_date, "X" * 200, row.credit_paise,
                   row.debit_paise, row.balance_paise, row.utr)
    with pytest.raises(ValueError, match="row 1: .* does not fit"):
        statement_pdf([wide], code, opening_paise=OPENING)
