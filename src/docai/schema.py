"""
The extraction schema for one bank-statement page.

Every value is requested as a string, exactly as printed. A JSON number is a
float once parsed, and the engine holds money as integer paise; Indian digit
grouping ("2,50,000.00") also invites a model to tidy a value it should copy.
Turning text into paise is the validator's job, with a strict parser that can
refuse. The schema's only job is to get the printed text back.
"""

from __future__ import annotations

import json
from typing import Any

# The columns of the statement table, left to right.
ROW_FIELDS = ("serial", "date", "narration", "ref_no", "debit", "credit", "balance")

_BLANK = " Use an empty string when the cell is blank."


def _text(description: str) -> dict[str, str]:
    return {"type": "string", "description": description}


STATEMENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "opening_balance": _text(
            "The opening balance printed above the table, exactly as printed."),
        "closing_balance": _text(
            "The closing balance printed below the table, exactly as printed."),
        "transactions": {
            "type": "array",
            "description": (
                "Every row of the transaction table, top to bottom, one object "
                "per printed row. Never merge, skip, reorder or add rows."),
            "items": {
                "type": "object",
                "properties": {
                    "serial": _text("The Sr No column, exactly as printed."),
                    "date": _text("The Date column, exactly as printed. Do not reformat it."),
                    "narration": _text(
                        "The Narration column, exactly as printed, on one line. "
                        "Do not correct, shorten or translate it."),
                    "ref_no": _text("The Ref No column, exactly as printed." + _BLANK),
                    "debit": _text(
                        "The Debit column, exactly as printed, with commas and "
                        "decimals. Do not convert it." + _BLANK),
                    "credit": _text(
                        "The Credit column, exactly as printed, with commas and "
                        "decimals. Do not convert it." + _BLANK),
                    "balance": _text(
                        "The Balance column, exactly as printed, with commas and decimals."),
                },
            },
        },
    },
}


def statement_schema_json() -> str:
    """The schema as the compact JSON string the Extract endpoint takes."""
    return json.dumps(STATEMENT_SCHEMA, separators=(",", ":"))
