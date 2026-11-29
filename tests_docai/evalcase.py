"""
A four-row statement, its answer key and a perfect Sarvam response, small enough to
damage one cell at a time in the scoring tests.

The balances chain from the opening 1,000.00, with 700.00 missing before row 3, so
the validator flags row 3 with a chain break of 70,000 paise and nothing else.
Dates are printed as the renderer prints them in each language.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from docai.render import LOCALES, format_date  # noqa: E402

OPENING = 100_000
GAP_SERIAL = "3"
GAP_PAISE = 70_000

# serial, day of August 2026, narration, ref_no, debit, credit, balance (paise)
STATEMENT = (
    (1, 1, "NEFT/ALPHA", "R1", None, 50_000, 150_000),
    (2, 2, "UPI/BETA", None, 20_000, None, 130_000),
    (3, 3, "IMPS/GAMMA", "R3", None, 5_000, 205_000),
    (4, 4, "NEFT/DELTA", "R4", 10_000, None, 195_000),
)
CLOSING = STATEMENT[-1][-1]
FIELDS = ("date", "narration", "ref_no", "debit", "credit", "balance")


def amount(paise: int | None) -> str | None:
    """Western grouping: every amount here is under a lakh, where it equals the Indian."""
    return None if paise is None else f"{paise // 100:,}.{paise % 100:02d}"


def make_key(name: str = "seed1_en_clean", *, seed: int = 1, language: str = "en",
             condition: str = "clean") -> dict[str, Any]:
    rows = []
    for serial, day, narration, ref_no, debit, credit, balance in STATEMENT:
        rows.append({
            "serial": serial, "date": format_date(date(2026, 8, day), LOCALES[language]),
            "narration": narration, "ref_no": ref_no,
            "debit": amount(debit), "credit": amount(credit), "balance": amount(balance),
            "debit_paise": debit, "credit_paise": credit, "balance_paise": balance,
        })
    return {
        "document": name, "seed": seed, "language": language, "condition": condition,
        "opening_balance_paise": OPENING, "closing_balance_paise": CLOSING,
        "gap_rows": [{"serial": int(GAP_SERIAL), "gap_paise": GAP_PAISE}],
        "rows": rows,
    }


def make_response(key: dict[str, Any]) -> dict[str, Any]:
    """What a perfect extraction of the key's document would return, with Sarvam's
    habit of reporting confidence 1 on a filled cell and 0 on a blank one."""
    transactions = [{"serial": str(row["serial"]), **{f: row[f] for f in FIELDS}}
                    for row in key["rows"]]
    notes = [{name: {"confidence": 0 if value is None else 1} for name, value in row.items()}
             for row in transactions]
    return {
        "status": "Completed",
        "result": {"opening_balance": f"INR {amount(OPENING)}",
                   "closing_balance": f"INR {amount(CLOSING)}",
                   "transactions": transactions},
        "annotations": {"transactions": notes},
    }


def write_document(corpus: Path, responses: Path | None, key: dict[str, Any],
                   response: dict[str, Any] | None = None) -> None:
    """Save a key, and a response unless `responses` is None, as the commands would."""
    corpus.mkdir(parents=True, exist_ok=True)
    (corpus / f"{key['document']}.key.json").write_text(
        json.dumps(key, ensure_ascii=False), encoding="utf-8")
    if responses is not None:
        responses.mkdir(parents=True, exist_ok=True)
        body = make_response(key) if response is None else response
        (responses / f"{key['document']}.response.json").write_text(
            json.dumps(body, ensure_ascii=False), encoding="utf-8")


def damaged(key: dict[str, Any], **row_changes: dict[str, Any]) -> dict[str, Any]:
    """A perfect response with cells of named rows replaced: damaged(key, r2={"debit": "9"})."""
    response = make_response(key)
    for name, changes in row_changes.items():
        response["result"]["transactions"][int(name.removeprefix("r")) - 1].update(changes)
    return response
