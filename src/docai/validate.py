"""
Validation of an extracted bank statement, before it reaches the reconciliation.

Extract returns what a model read off the page, and a model can misread a digit
without any sign of it: the recorded probe reports the same confidence on every
filled cell. A bank statement carries its own check instead. Each row's balance
must equal the previous balance plus credit minus debit, starting from the
opening balance and ending at the closing balance.

Every extracted row ends in exactly one of two places:

    accepted     becomes a BankRow for the engine. It may carry a flag.
    quarantined  held back, with the reasons. The engine never sees it.

Row checks come first, and a row that fails any of them is quarantined: a valid
date, exactly one of debit or credit set and above zero, a balance, a narration.
Then the balance chain is walked, and a broken link is read in one of two ways:

  * A row whose balance does not follow from the row before it, while the row
    after it is off by exactly the opposite amount, has a misread balance cell:
    the chain closes again across the pair, so the amounts are right and only
    the balance is wrong. The row is quarantined, because the engine would
    otherwise report two false gaps. The printed closing balance stands in for
    the row after the last one.
  * A break with no such partner is isolated. It is a statement line missing
    before the row, or an amount misread in the row. The row is accepted with a
    CHAIN_BREAK flag and the gap, and the engine reports it: it already reports
    a missing statement line, and a misread amount will not match its settlement.

Amounts are text, parsed to integer paise by the engine's own core helper, and
never rounded: a value the parser cannot read exactly is rejected. Sarvam's
normalized_value floats are not used.

Narration is attacker-controlled text (a payer chooses it). It is length
limited, refused if it holds control characters (a terminal escape sequence
would otherwise reach whoever reads the report), and only ever carried as data.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any

from core import paise_to_rupees_str, rupees_to_paise
from matcher import BankRow

MAX_NARRATION_CHARS = 300
MAX_REFERENCE_CHARS = 40
_MAX_AMOUNT_CHARS = 30
_ECHO_CHARS = 48
_ROW_ID_WIDTH = 6

# Plain digits, or Indian grouping (the last group is three digits, the rest
# two). [0-9] and not \d: \d also matches Devanagari and Bengali digits, which
# Decimal would then read as numbers.
_AMOUNT = re.compile(
    r"(?P<whole>[0-9]+|[0-9]{1,2}(?:,[0-9]{2})*,[0-9]{3})(?:\.(?P<fraction>[0-9]+))?")
_NEGATIVE_MARKS = ("-", "−", "(")
_DATE_NUMERIC = re.compile(r"[0-9]{2}/[0-9]{2}/[0-9]{4}")
# DD <month name> YYYY as the Hindi and Bengali statements print it: a two-digit
# ASCII day, one space, the month name, one space, a four-digit ASCII year.
_DATE_NAMED = re.compile(r"(?P<day>[0-9]{2}) (?P<month>\S+) (?P<year>[0-9]{4})")
# Copied from render.LOCALES, which cannot be imported here (it needs the PDF
# library); a test fails if the two lists ever differ. The scripts do not
# overlap, so one flat lookup is unambiguous. Matching is on exact code points:
# a canonically equivalent spelling is refused, which quarantines the row
# instead of guessing.
_MONTH_NAMES: dict[str, tuple[str, ...]] = {
    "hi": ("जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त",
           "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"),
    "bn": ("জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট",
           "সেপ্টেম্বর", "অক্টোবর", "নভেম্বর", "ডিসেম্বর"),
}
_MONTH_NUMBER = {name: number for names in _MONTH_NAMES.values()
                 for number, name in enumerate(names, start=1)}
_CURRENCY_PREFIX = re.compile(r"INR\s*")


class Code(str, Enum):
    """What is wrong with a row or a statement."""

    # A row is quarantined for one or more of these.
    ROW_NOT_AN_OBJECT = "ROW_NOT_AN_OBJECT"
    NOT_TEXT = "NOT_TEXT"
    UNPARSEABLE_AMOUNT = "UNPARSEABLE_AMOUNT"
    NEGATIVE_AMOUNT = "NEGATIVE_AMOUNT"
    TOO_MANY_DECIMALS = "TOO_MANY_DECIMALS"
    BAD_DATE = "BAD_DATE"
    NO_AMOUNT = "NO_AMOUNT"
    BOTH_DEBIT_AND_CREDIT = "BOTH_DEBIT_AND_CREDIT"
    ZERO_AMOUNT = "ZERO_AMOUNT"
    MISSING_BALANCE = "MISSING_BALANCE"
    EMPTY_NARRATION = "EMPTY_NARRATION"
    BAD_NARRATION = "BAD_NARRATION"
    BAD_REFERENCE = "BAD_REFERENCE"
    MISREAD_BALANCE = "MISREAD_BALANCE"
    DUPLICATE_ROW = "DUPLICATE_ROW"
    # A row is accepted with one of these as a flag.
    CHAIN_BREAK = "CHAIN_BREAK"
    CHAIN_UNVERIFIED = "CHAIN_UNVERIFIED"
    # The statement as a whole.
    NO_ROWS = "NO_ROWS"
    OPENING_UNREADABLE = "OPENING_UNREADABLE"
    CLOSING_UNREADABLE = "CLOSING_UNREADABLE"
    CLOSING_MISMATCH = "CLOSING_MISMATCH"
    CLOSING_UNVERIFIED = "CLOSING_UNVERIFIED"


class Rejected(ValueError):
    """A single value that cannot be read exactly. `code` says why."""

    def __init__(self, code: Code, message: str) -> None:
        super().__init__(message)
        self.code = code


class StatementShapeError(ValueError):
    """The extraction result is not shaped like a statement at all. That is a
    broken contract with the extractor, not a data-quality finding."""


@dataclass(frozen=True)
class Finding:
    code: Code
    message: str
    # Stated minus expected, in paise, for the chain findings: positive means
    # the balance rose by more than the row explains.
    gap_paise: int | None = None


@dataclass(frozen=True)
class AcceptedRow:
    index: int            # 1-based position among the extracted rows
    serial: str | None    # the Sr No cell as printed, kept to join against a key
    row: BankRow
    flags: tuple[Finding, ...] = ()


@dataclass(frozen=True)
class QuarantinedRow:
    index: int
    serial: str | None
    raw: Any              # the row exactly as extracted; data, never trusted
    reasons: tuple[Finding, ...]


@dataclass(frozen=True)
class ValidationResult:
    extracted: int
    accepted: tuple[AcceptedRow, ...]
    quarantined: tuple[QuarantinedRow, ...]
    problems: tuple[Finding, ...]    # about the statement as a whole

    @property
    def flagged(self) -> tuple[AcceptedRow, ...]:
        return tuple(a for a in self.accepted if a.flags)

    def bank_rows(self) -> list[BankRow]:
        """The accepted rows, in statement order, for the engine."""
        return [a.row for a in self.accepted]


# --------------------------------------------------------------------------
# One value at a time
# --------------------------------------------------------------------------

def _show(value: object) -> str:
    """A value for a message: repr escapes control characters, and the length is
    capped, so a hostile cell cannot spoof or flood a report."""
    text = repr(value)
    return text if len(text) <= _ECHO_CHARS else text[:_ECHO_CHARS - 3] + "..."


def _is_blank(value: object) -> bool:
    """Sarvam returns null for an empty cell; an empty string means the same."""
    return value is None or (isinstance(value, str) and not value.strip())


def parse_amount(value: object) -> int:
    """Printed rupees to integer paise, or Rejected. Never rounds."""
    if not isinstance(value, str):
        raise Rejected(Code.NOT_TEXT, f"expected the amount as printed text, got {_show(value)}")
    text = value.strip()
    if text.startswith(_NEGATIVE_MARKS):
        raise Rejected(Code.NEGATIVE_AMOUNT, f"{_show(value)} is negative")
    match = _AMOUNT.fullmatch(text) if len(text) <= _MAX_AMOUNT_CHARS else None
    if match is None:
        raise Rejected(Code.UNPARSEABLE_AMOUNT,
                       f"{_show(value)} is not an amount in plain or Indian digit grouping")
    fraction = match["fraction"] or ""
    if len(fraction) > 2:
        raise Rejected(Code.TOO_MANY_DECIMALS,
                       f"{_show(value)} has more than two decimal places; "
                       "rounding it would hide a misread digit")
    return rupees_to_paise(f"{match['whole'].replace(',', '')}.{fraction or '0'}")


def parse_date(value: object) -> date:
    """A printed date to a date, or Rejected. Two layouts are read: DD/MM/YYYY, and
    DD <month name> YYYY with a Hindi or Bengali month name, as the renderer prints
    them. Any other layout is refused until a renderer produces it."""
    if not isinstance(value, str):
        raise Rejected(Code.BAD_DATE, f"expected the date as printed text, got {_show(value)}")
    text = value.strip()
    if _DATE_NUMERIC.fullmatch(text):
        try:
            return datetime.strptime(text, "%d/%m/%Y").date()
        except ValueError:
            raise Rejected(Code.BAD_DATE,
                           f"{_show(value)} is not a real calendar date") from None
    named = _DATE_NAMED.fullmatch(text)
    if named is None or named["month"] not in _MONTH_NUMBER:
        raise Rejected(Code.BAD_DATE,
                       f"{_show(value)} is not DD/MM/YYYY or DD <Hindi or Bengali month> YYYY")
    try:
        return date(int(named["year"]), _MONTH_NUMBER[named["month"]], int(named["day"]))
    except ValueError:
        raise Rejected(Code.BAD_DATE, f"{_show(value)} is not a real calendar date") from None


def _clean_text(value: object, *, limit: int, bad: Code) -> str:
    if not isinstance(value, str):
        raise Rejected(Code.NOT_TEXT, f"expected text, got {_show(value)}")
    text = value.strip()
    if len(text) > limit:
        raise Rejected(bad, f"{len(text)} characters, more than the {limit} allowed")
    if any(unicodedata.category(ch) == "Cc" for ch in text):
        raise Rejected(bad, "contains a control character")
    return text


def _signed(paise: int) -> str:
    return ("+" if paise > 0 else "") + paise_to_rupees_str(paise)


# --------------------------------------------------------------------------
# One row at a time
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class _Parsed:
    """A row that passed every row-level check."""

    index: int
    serial: str | None
    raw: Mapping[str, Any]
    value_date: date
    narration: str
    utr: str | None
    credit: int | None
    debit: int | None
    balance: int

    @property
    def movement(self) -> int:
        return (self.credit or 0) - (self.debit or 0)

    def content(self) -> tuple[Any, ...]:
        return (self.value_date, self.narration, self.utr, self.credit, self.debit, self.balance)


@dataclass(frozen=True)
class _Unusable:
    """A row that failed a row-level check. `stated_balance` is the balance cell
    if it could be read, so the chain can carry on past this row."""

    index: int
    serial: str | None
    raw: Any
    reasons: tuple[Finding, ...]
    stated_balance: int | None
    is_duplicate: bool = False


def _serial_of(raw: object) -> str | None:
    value = raw.get("serial") if isinstance(raw, Mapping) else None
    return (value.strip() or None) if isinstance(value, str) else None


def _read_row(index: int, raw: object) -> _Parsed | _Unusable:
    if not isinstance(raw, Mapping):
        finding = Finding(Code.ROW_NOT_AN_OBJECT, f"the row is {_show(raw)}, not an object")
        return _Unusable(index, None, raw, (finding,), None)

    found: list[Finding] = []

    def read(field: str, parse: Callable[[object], Any], value: object) -> Any:
        try:
            return parse(value)
        except Rejected as exc:
            found.append(Finding(exc.code, f"{field}: {exc}"))
            return None

    value_date = read("date", parse_date, raw.get("date"))

    narration = None
    if _is_blank(raw.get("narration")):
        found.append(Finding(Code.EMPTY_NARRATION, "narration is blank"))
    else:
        narration = read("narration", lambda v: _clean_text(
            v, limit=MAX_NARRATION_CHARS, bad=Code.BAD_NARRATION), raw["narration"])

    utr = None
    if not _is_blank(raw.get("ref_no")):
        utr = read("ref_no", lambda v: _clean_text(
            v, limit=MAX_REFERENCE_CHARS, bad=Code.BAD_REFERENCE), raw["ref_no"])

    present = [name for name in ("debit", "credit") if not _is_blank(raw.get(name))]
    amounts = {name: read(name, parse_amount, raw[name]) for name in present}
    if not present:
        found.append(Finding(Code.NO_AMOUNT, "neither debit nor credit is set"))
    elif len(present) == 2:
        found.append(Finding(Code.BOTH_DEBIT_AND_CREDIT, "both debit and credit are set"))
    elif amounts[present[0]] == 0:
        found.append(Finding(Code.ZERO_AMOUNT, f"{present[0]} is zero"))

    balance = None
    if _is_blank(raw.get("balance")):
        found.append(Finding(Code.MISSING_BALANCE, "balance is blank"))
    else:
        balance = read("balance", parse_amount, raw["balance"])

    serial = _serial_of(raw)
    if found:
        return _Unusable(index, serial, raw, tuple(found), balance)
    return _Parsed(index, serial, raw, value_date, narration, utr,
                   amounts.get("credit"), amounts.get("debit"), balance)


def _mark_duplicates(items: list[_Parsed | _Unusable]) -> list[_Parsed | _Unusable]:
    """Quarantine a row that repeats the one before it in every field, balance
    included. That cannot be a real second transaction: every amount is above
    zero, so the balance of a genuine next row always differs."""
    marked: list[_Parsed | _Unusable] = []
    previous: tuple[Any, ...] | None = None
    for item in items:
        if isinstance(item, _Parsed):
            content = item.content()
            if content == previous:
                finding = Finding(Code.DUPLICATE_ROW,
                                  "repeats the previous row in every field, balance included")
                item = _Unusable(item.index, item.serial, item.raw, (finding,),
                                 item.balance, is_duplicate=True)
            previous = content
        else:
            previous = None
        marked.append(item)
    return marked


# --------------------------------------------------------------------------
# The balance chain
# --------------------------------------------------------------------------

def _following(items: list[_Parsed | _Unusable], position: int,
               closing: int | None) -> tuple[int, int] | None:
    """The (balance, movement) of whatever comes after items[position]: the next
    row if it is usable, or the printed closing balance after the last row."""
    if position + 1 < len(items):
        nxt = items[position + 1]
        return (nxt.balance, nxt.movement) if isinstance(nxt, _Parsed) else None
    return None if closing is None else (closing, 0)


def _closes_across(row: _Parsed, gap: int, following: tuple[int, int] | None) -> bool:
    """True if what follows is off by exactly the opposite of this row's gap,
    measured from this row's stated balance: then the stated balance is the
    only thing standing between a clean chain and a broken one."""
    if following is None:
        return False
    balance, movement = following
    return balance - (row.balance + movement) == -gap


def _accept(item: _Parsed, id_prefix: str, *flags: Finding) -> AcceptedRow:
    row = BankRow(bank_txn_id=f"{id_prefix}{item.index:0{_ROW_ID_WIDTH}d}",
                  value_date=item.value_date, description=item.narration,
                  credit_paise=item.credit, debit_paise=item.debit,
                  balance_paise=item.balance, utr=item.utr)
    return AcceptedRow(item.index, item.serial, row, flags)


def _verify_chain(items: list[_Parsed | _Unusable], opening: int | None, closing: int | None,
                  id_prefix: str) -> tuple[list[AcceptedRow], list[QuarantinedRow], int | None]:
    """Sort every item into accepted or quarantined. Also returns the balance
    the chain ended on, for the closing check."""
    accepted: list[AcceptedRow] = []
    quarantined: list[QuarantinedRow] = []
    anchor = opening  # the balance the next row must start from; None if unknown

    for position, item in enumerate(items):
        if isinstance(item, _Unusable):
            quarantined.append(QuarantinedRow(item.index, item.serial, item.raw, item.reasons))
            if not item.is_duplicate:
                anchor = item.stated_balance
            continue

        if anchor is None:
            accepted.append(_accept(item, id_prefix, Finding(
                Code.CHAIN_UNVERIFIED,
                "the balance before this row is unknown, so it was not checked")))
            anchor = item.balance
            continue

        expected = anchor + item.movement
        gap = item.balance - expected
        if gap == 0:
            accepted.append(_accept(item, id_prefix))
            anchor = item.balance
        elif _closes_across(item, gap, _following(items, position, closing)):
            reason = Finding(
                Code.MISREAD_BALANCE,
                f"balance {paise_to_rupees_str(item.balance)} is {_signed(gap)} off what the "
                f"previous balance and this row's amount give ({paise_to_rupees_str(expected)}), "
                "and what follows is off by the opposite amount: the balance cell was misread",
                gap)
            quarantined.append(QuarantinedRow(item.index, item.serial, item.raw, (reason,)))
            anchor = expected
        else:
            accepted.append(_accept(item, id_prefix, Finding(
                Code.CHAIN_BREAK,
                f"balance {paise_to_rupees_str(item.balance)} does not follow from the previous "
                f"balance {paise_to_rupees_str(anchor)} and this row's movement "
                f"{_signed(item.movement)} (expected {paise_to_rupees_str(expected)}, "
                f"gap {_signed(gap)})",
                gap)))
            anchor = item.balance
    return accepted, quarantined, anchor


# --------------------------------------------------------------------------
# The statement
# --------------------------------------------------------------------------

def _statement_balance(value: object, label: str, code: Code,
                       problems: list[Finding]) -> int | None:
    """The opening or closing balance, which the page prints as 'INR 2,50,000.00'."""
    if _is_blank(value):
        problems.append(Finding(code, f"{label} is missing"))
        return None
    try:
        text = value
        if isinstance(value, str):
            text = value.strip()
            prefix = _CURRENCY_PREFIX.match(text)
            text = text[prefix.end():] if prefix else text
        return parse_amount(text)
    except Rejected as exc:
        problems.append(Finding(code, f"{label}: {exc}"))
        return None


def _check_closing(last_balance: int | None, closing: int | None) -> Finding | None:
    if closing is None:
        return None  # already reported as unreadable
    if last_balance is None:
        return Finding(Code.CLOSING_UNVERIFIED,
                       "the last balance could not be read, so the closing balance was not checked")
    if last_balance != closing:
        gap = last_balance - closing
        return Finding(
            Code.CLOSING_MISMATCH,
            f"the chain ends at {paise_to_rupees_str(last_balance)} but the closing balance is "
            f"{paise_to_rupees_str(closing)} (gap {_signed(gap)}): a row may be missing from "
            "the end, or the last balance misread",
            gap)
    return None


def validate_statement(result: Mapping[str, Any], *, id_prefix: str = "STM") -> ValidationResult:
    """Validate the `result` of an Extract job. Row ids are position based
    (STM000001 ...), because the statement has no transaction id column."""
    if not isinstance(result, Mapping):
        raise StatementShapeError("the extraction result is not an object")
    transactions = result.get("transactions")
    if not isinstance(transactions, list):
        raise StatementShapeError("the extraction result has no 'transactions' list")

    problems: list[Finding] = []
    opening = _statement_balance(result.get("opening_balance"), "opening balance",
                                 Code.OPENING_UNREADABLE, problems)
    closing = _statement_balance(result.get("closing_balance"), "closing balance",
                                 Code.CLOSING_UNREADABLE, problems)

    items = _mark_duplicates([_read_row(i, raw) for i, raw in enumerate(transactions, start=1)])
    accepted, quarantined, last_balance = _verify_chain(items, opening, closing, id_prefix)

    if not items:
        problems.append(Finding(Code.NO_ROWS, "the statement has no transaction rows"))
    else:
        mismatch = _check_closing(last_balance, closing)
        if mismatch:
            problems.append(mismatch)

    # A row lost here would reconcile as if it were never on the statement.
    if len(accepted) + len(quarantined) != len(items):
        raise RuntimeError("the validator lost a row: accepted + quarantined != extracted")
    return ValidationResult(extracted=len(items), accepted=tuple(accepted),
                            quarantined=tuple(quarantined), problems=tuple(problems))
