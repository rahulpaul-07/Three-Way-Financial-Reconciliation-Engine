"""
Render the engine's bank rows as a statement PDF, so the document front end can
be tested against a known answer: the rows printed here are the rows in
bank.csv, and nothing else is the answer.

Three languages. English is the built-in Helvetica with DD/MM/YYYY dates. Hindi
and Bengali localise only the title, the labels, the column headings and the
month names, in a vendored Noto font shaped with HarfBuzz. Everything else stays
as an English statement prints it: narrations and reference numbers are English,
and every digit is an ASCII digit, so a reader is tested on the script and
layout and not on a second numeral system. Amounts use Indian digit grouping, as
a real statement does, because "2,50,000.00" is exactly what a reader has to
handle.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from fpdf import FPDF
from fpdf.fonts import FontFace

from matcher import BankRow

FONT_DIR = Path(__file__).resolve().parent / "fonts"

# Millimetres on landscape A4 (277 usable): wide enough that a 55-character
# narration stays on one line, so one printed line is one transaction.
_COL_WIDTHS = (14, 24, 110, 38, 28, 28, 35)
_ALIGNS = ("CENTER", "LEFT", "LEFT", "LEFT", "RIGHT", "RIGHT", "RIGHT")

# A fixed date, so the same rows always produce the same bytes.
PDF_CREATED = datetime(2026, 9, 15)

_LAKH_GROUPING = re.compile(r"(?<=\d)(?=(?:\d\d)+\d$)")


@dataclass(frozen=True)
class Locale:
    """The words a statement prints. `font` is a vendored family, or None for Helvetica."""

    code: str
    font: str | None
    title: str
    account: str
    period: str          # has {start} and {end}
    opening: str         # has {amount}
    closing: str         # has {amount}
    headers: tuple[str, str, str, str, str, str, str]
    months: tuple[str, ...] | None   # None: numeric DD/MM/YYYY


LOCALES: dict[str, Locale] = {
    "en": Locale(
        code="en", font=None,
        title="STATEMENT OF ACCOUNT", account="Current Account",
        period="Period: {start} to {end}",
        opening="Opening Balance: INR {amount}", closing="Closing Balance: INR {amount}",
        headers=("Sr No", "Date", "Narration", "Ref No", "Debit", "Credit", "Balance"),
        months=None,
    ),
    "hi": Locale(
        code="hi", font="NotoSansDevanagari",
        title="खाता विवरण", account="चालू खाता",
        period="अवधि: {start} से {end}",
        opening="प्रारंभिक शेष: INR {amount}", closing="अंतिम शेष: INR {amount}",
        headers=("क्र.सं.", "दिनांक", "विवरण", "संदर्भ संख्या", "डेबिट", "क्रेडिट", "शेष"),
        months=("जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त",
                "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"),
    ),
    "bn": Locale(
        code="bn", font="NotoSansBengali",
        title="অ্যাকাউন্ট বিবরণী", account="চলতি হিসাব",
        period="সময়কাল: {start} থেকে {end}",
        opening="প্রারম্ভিক ব্যালেন্স: INR {amount}", closing="সমাপনী ব্যালেন্স: INR {amount}",
        headers=("ক্র.নং", "তারিখ", "বিবরণ", "রেফারেন্স নং", "ডেবিট", "ক্রেডিট", "ব্যালেন্স"),
        months=("জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট",
                "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর"),
    ),
}
LANGUAGES = tuple(LOCALES)


def format_inr(paise: int) -> str:
    """Display only: 25000000 -> '2,50,000.00'. Never used for arithmetic."""
    if paise < 0:
        raise ValueError("a statement amount is not negative")
    rupees, rem = divmod(paise, 100)
    return f"{_LAKH_GROUPING.sub(',', str(rupees))}.{rem:02d}"


def _amount(paise: int | None) -> str:
    return "" if paise is None else format_inr(paise)


def format_date(day: date, locale: Locale) -> str:
    """'10/08/2026' in English; '10 अगस्त 2026' in Hindi. Digits stay ASCII."""
    if locale.months is None:
        return day.strftime("%d/%m/%Y")
    return f"{day.day:02d} {locale.months[day.month - 1]} {day.year}"


def printed_row(serial: int, row: BankRow, loc: Locale) -> tuple[str, str, str, str, str, str, str]:
    """The seven strings a statement prints for one row; '' is an empty cell.

    Shared by the page and by the answer key, so the key is what was printed.
    """
    return (str(serial), format_date(row.value_date, loc), row.description, row.utr or "",
            _amount(row.debit_paise), _amount(row.credit_paise), format_inr(row.balance_paise))


def _register_font(pdf: FPDF, family: str) -> None:
    for style, suffix in (("", "Regular"), ("B", "Bold")):
        pdf.add_font(family, style, str(FONT_DIR / f"{family}-{suffix}.ttf"))
    pdf.set_text_shaping(True)   # conjuncts and vowel signs need the shaper


def _require_one_line_cells(pdf: FPDF, cells: list[tuple[str, ...]]) -> None:
    """One printed line must be one transaction, so a wrapping cell is refused."""
    for serial, row in enumerate(cells, start=1):
        for text, width in zip(row, _COL_WIDTHS, strict=True):
            if pdf.get_string_width(text) > width - 2 * pdf.c_margin:
                raise ValueError(f"row {serial}: {text!r} does not fit its column on one line")


def statement_pdf(rows: list[BankRow], language: str = "en", *, opening_paise: int) -> bytes:
    """Render `rows` as a one-table statement, in the order given.

    `opening_paise` is the account's opening balance, printed above the table. It has
    no default on purpose: worked back from the first row it would make the page chain
    from its own first line, and a statement line missing before row one would vanish
    from the document.
    """
    if not rows:
        raise ValueError("a statement needs at least one row")
    if language not in LOCALES:
        raise ValueError(f"unknown language {language!r}; expected one of {LANGUAGES}")
    loc = LOCALES[language]

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_creation_date(PDF_CREATED)
    pdf.set_margins(10, 10, 10)
    family = loc.font or "Helvetica"
    if loc.font:
        _register_font(pdf, loc.font)
    pdf.add_page()

    pdf.set_font(family, "B", 14)
    pdf.cell(0, 8, loc.title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(family, "", 9)
    period = loc.period.format(start=format_date(rows[0].value_date, loc),
                               end=format_date(rows[-1].value_date, loc))
    pdf.cell(0, 5, f"{loc.account}    {period}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, loc.opening.format(amount=format_inr(opening_paise)),
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    pdf.set_font(family, "", 8)
    cells = [printed_row(serial, r, loc) for serial, r in enumerate(rows, start=1)]
    _require_one_line_cells(pdf, cells)
    with pdf.table(
        col_widths=_COL_WIDTHS, text_align=_ALIGNS, line_height=5.5,
        headings_style=FontFace(emphasis="BOLD", fill_color=(230, 230, 230)),
    ) as table:
        table.row(loc.headers)
        for cell_row in cells:
            table.row(cell_row)

    pdf.ln(2)
    pdf.set_font(family, "", 9)
    pdf.cell(0, 5, loc.closing.format(amount=format_inr(rows[-1].balance_paise)),
             new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def render_statement(rows: list[BankRow], path: Path, language: str = "en", *,
                     opening_paise: int) -> None:
    """Write the statement PDF for `rows` to `path`."""
    path.write_bytes(statement_pdf(rows, language, opening_paise=opening_paise))
