"""
Render the engine's bank rows as a statement PDF, so the document front end can
be tested against a known answer: the rows printed here are the rows in
bank.csv, and nothing else is the answer.

English only, in the built-in Helvetica font; Hindi and Bengali need vendored
fonts and are a later step. Amounts use Indian digit grouping, as a real
statement does, because "2,50,000.00" is exactly what a reader has to handle.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from fpdf import FPDF
from fpdf.fonts import FontFace

from matcher import BankRow

HEADERS = ("Sr No", "Date", "Narration", "Ref No", "Debit", "Credit", "Balance")
# Millimetres on landscape A4 (277 usable): wide enough that a 55-character
# narration stays on one line, so one printed line is one transaction.
_COL_WIDTHS = (14, 24, 110, 38, 28, 28, 35)
_ALIGNS = ("CENTER", "LEFT", "LEFT", "LEFT", "RIGHT", "RIGHT", "RIGHT")

# A fixed date, so the same rows always produce the same bytes.
_PDF_CREATED = datetime(2026, 9, 15)

_LAKH_GROUPING = re.compile(r"(?<=\d)(?=(?:\d\d)+\d$)")


def format_inr(paise: int) -> str:
    """Display only: 25000000 -> '2,50,000.00'. Never used for arithmetic."""
    if paise < 0:
        raise ValueError("a statement amount is not negative")
    rupees, rem = divmod(paise, 100)
    return f"{_LAKH_GROUPING.sub(',', str(rupees))}.{rem:02d}"


def _amount(paise: int | None) -> str:
    return "" if paise is None else format_inr(paise)


def _date(row: BankRow) -> str:
    return row.value_date.strftime("%d/%m/%Y")


def render_statement(rows: list[BankRow], path: Path) -> None:
    """Write `rows` to `path` as a one-table statement, in the order given."""
    if not rows:
        raise ValueError("a statement needs at least one row")
    opening = rows[0].balance_paise - rows[0].movement_paise

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_creation_date(_PDF_CREATED)
    pdf.set_margins(10, 10, 10)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 8, "STATEMENT OF ACCOUNT", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 5, f"Current Account    Period: {_date(rows[0])} to {_date(rows[-1])}",
             new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, f"Opening Balance: INR {format_inr(opening)}",
             new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    pdf.set_font("Helvetica", "", 8)
    with pdf.table(
        col_widths=_COL_WIDTHS, text_align=_ALIGNS, line_height=5.5,
        headings_style=FontFace(emphasis="BOLD", fill_color=(230, 230, 230)),
    ) as table:
        table.row(HEADERS)
        for serial, r in enumerate(rows, start=1):
            table.row((str(serial), _date(r), r.description, r.utr or "",
                       _amount(r.debit_paise), _amount(r.credit_paise),
                       format_inr(r.balance_paise)))

    pdf.ln(2)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 5, f"Closing Balance: INR {format_inr(rows[-1].balance_paise)}",
             new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(path))
