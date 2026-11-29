"""Shared helpers for the document front end tests."""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from matcher import BankRow  # noqa: E402

Step = tuple[int | None, int | None, int]   # (credit, debit, paise missing before this row)


def build_rows(opening_paise: int, steps: list[Step]) -> list[BankRow]:
    """A statement that chains from `opening_paise`, with `missing` paise absent before a row."""
    rows: list[BankRow] = []
    balance = opening_paise
    for number, (credit, debit, missing) in enumerate(steps, start=1):
        balance += missing + (credit or 0) - (debit or 0)
        rows.append(BankRow(
            bank_txn_id=f"BNK{number:06d}",
            value_date=date(2026, 8, 10) + timedelta(days=number),
            description=f"NEFT CR-TEST0000{number:03d}-RAZORPAY SOFTWARE PVT LTD",
            credit_paise=credit, debit_paise=debit, balance_paise=balance,
            utr=f"RZP{number:09d}" if credit else None,
        ))
    return rows


@pytest.fixture(scope="session")
def make_rows() -> Callable[[int, list[Step]], list[BankRow]]:
    return build_rows
