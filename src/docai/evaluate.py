"""
Scoring of recorded Sarvam Extract responses against the corpus answer keys.

Offline: nothing here reads the API key or touches the network.

A key row and an extracted row are joined by the serial (Sr No) cell. Each of the
six printed fields of a key row is one cell, scored right or wrong:

    date, narration, ref_no   the same text, exactly. null and "" both mean blank.
    debit, credit, balance    the same integer paise. A text the validator's strict
                              parser rejects is wrong, so is a value that is not text.

A key row that was never extracted has all six cells wrong, even the blank ones. An
extracted row that joins to no key row (a serial that was invented or repeated) has
no cells to score, and is carried on its own as a wrong row.

The validator is run on every response, and each row is given its verdict: accepted
clean, accepted with a flag, quarantined, or not extracted. A silent error is a row
with something wrong in it that the validator accepted without a flag, which is the
case the validator exists to prevent.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from docai.corpus import CONDITIONS
from docai.render import LANGUAGES
from docai.validate import (
    Code,
    Rejected,
    StatementShapeError,
    ValidationResult,
    parse_amount,
    validate_statement,
)

FIELDS = ("date", "narration", "ref_no", "debit", "credit", "balance")
_AMOUNT_FIELDS = ("debit", "credit", "balance")
KEY_SUFFIX = ".key.json"
RESPONSE_SUFFIX = ".response.json"
Z_95 = 1.96
NO_SERIAL = "(no serial)"
_KEY_ROW_NAMES = frozenset(("serial", *FIELDS, "debit_paise", "credit_paise", "balance_paise"))
_GAP_ROW_NAMES = frozenset(("serial", "gap_paise"))


class EvalError(Exception):
    """The corpus or the recorded responses cannot be scored."""


class Verdict(str, Enum):
    CLEAN = "accepted clean"
    FLAGGED = "accepted with a flag"
    QUARANTINED = "quarantined"
    NOT_EXTRACTED = "not extracted"


@dataclass(frozen=True)
class Cell:
    document: str
    serial: str
    field: str
    key: str | None         # the key's printed text
    extracted: Any          # as it came back; None when blank or when the row is missing
    row_found: bool
    correct: bool
    confidence: float | None    # Sarvam's per-field confidence, None when not reported

    @property
    def filled(self) -> bool:
        """The extractor put something in the cell."""
        return not _blank(self.extracted)


@dataclass(frozen=True)
class RowResult:
    document: str
    serial: str
    verdict: Verdict
    codes: tuple[Code, ...]         # why it was flagged or quarantined
    wrong_fields: tuple[str, ...]
    in_key: bool = True
    is_key_gap: bool = False        # the key says a statement line is missing before it

    @property
    def is_wrong(self) -> bool:
        return bool(self.wrong_fields) or not self.in_key

    @property
    def is_silent(self) -> bool:
        """Something is wrong in the row and the validator let it through unmarked."""
        return self.is_wrong and self.verdict is Verdict.CLEAN


@dataclass(frozen=True)
class GapCheck:
    expected: tuple[tuple[str, int], ...]   # (serial, gap in paise) from the key
    flagged: tuple[tuple[str, int], ...]    # every CHAIN_BREAK the validator raised

    @property
    def exact(self) -> bool:
        return sorted(self.expected) == sorted(self.flagged)


@dataclass(frozen=True)
class DocumentScore:
    name: str
    seed: int
    language: str
    condition: str
    cells: tuple[Cell, ...]
    rows: tuple[RowResult, ...]
    gap: GapCheck
    problems: tuple[Code, ...]      # findings about the statement as a whole


@dataclass(frozen=True)
class Evaluation:
    scores: tuple[DocumentScore, ...]
    not_recorded: tuple[str, ...]   # documents with a key and no saved response


@dataclass(frozen=True)
class Tally:
    correct: int
    n: int

    @property
    def interval(self) -> tuple[float, float]:
        return wilson_interval(self.correct, self.n)


# --------------------------------------------------------------------------
# Statistics
# --------------------------------------------------------------------------

def wilson_interval(successes: int, n: int, z: float = Z_95) -> tuple[float, float]:
    """Wilson score interval for a proportion (95% by default), as fractions."""
    if n <= 0 or not 0 <= successes <= n:
        raise ValueError(f"need 0 <= successes <= n and n > 0, got {successes} of {n}")
    p = successes / n
    denominator = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denominator
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return max(0.0, centre - half), min(1.0, centre + half)


def tally_cells(cells: tuple[Cell, ...] | list[Cell]) -> Tally:
    return Tally(sum(1 for c in cells if c.correct), len(cells))


# --------------------------------------------------------------------------
# One cell
# --------------------------------------------------------------------------

def _blank(value: object) -> bool:
    return value is None or value == ""


def _text_matches(key: object, value: object) -> bool:
    return (None if _blank(key) else key) == (None if _blank(value) else value)


def _amount_matches(key_paise: int | None, value: object) -> bool:
    if _blank(value):
        return key_paise is None
    if not isinstance(value, str):
        return False
    try:
        return parse_amount(value) == key_paise
    except Rejected:
        return False


def _confidence(annotations: object, position: int | None, field: str) -> float | None:
    """The per-field confidence for the row at `position`, or None if not reported."""
    if position is None or not isinstance(annotations, Mapping):
        return None
    rows = annotations.get("transactions")
    if not isinstance(rows, list) or position > len(rows) or not isinstance(rows[position - 1],
                                                                            Mapping):
        return None
    node = rows[position - 1].get(field)
    value = node.get("confidence") if isinstance(node, Mapping) else None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _score_cells(document: str, key_row: Mapping[str, Any], position: int | None,
                 extracted: Mapping[str, Any] | None, annotations: object) -> list[Cell]:
    found = extracted is not None
    cells = []
    for field in FIELDS:
        value = extracted.get(field) if extracted is not None else None
        if field in _AMOUNT_FIELDS:
            right = _amount_matches(key_row[f"{field}_paise"], value)
        else:
            right = _text_matches(key_row[field], value)
        cells.append(Cell(document, str(key_row["serial"]), field, key_row[field], value, found,
                          found and right, _confidence(annotations, position, field)))
    return cells


# --------------------------------------------------------------------------
# One document
# --------------------------------------------------------------------------

def _verdicts(out: ValidationResult) -> dict[int, tuple[Verdict, tuple[Code, ...]]]:
    verdicts: dict[int, tuple[Verdict, tuple[Code, ...]]] = {}
    for row in out.accepted:
        codes = tuple(flag.code for flag in row.flags)
        verdicts[row.index] = (Verdict.FLAGGED if codes else Verdict.CLEAN, codes)
    for held in out.quarantined:
        verdicts[held.index] = (Verdict.QUARANTINED, tuple(r.code for r in held.reasons))
    return verdicts


def _serial(row: object) -> str | None:
    value = row.get("serial") if isinstance(row, Mapping) else None
    return str(value).strip() if value is not None else None


def _flagged_gaps(out: ValidationResult) -> tuple[tuple[str, int], ...]:
    return tuple((row.serial or NO_SERIAL, flag.gap_paise)
                 for row in out.accepted for flag in row.flags
                 if flag.code is Code.CHAIN_BREAK and flag.gap_paise is not None)


def _require(where: str, mapping: object, names: frozenset[str]) -> None:
    if not isinstance(mapping, Mapping) or not names <= mapping.keys():
        raise EvalError(f"{where}: expected an object with {sorted(names)}")


def score_document(key: Mapping[str, Any], response: Mapping[str, Any]) -> DocumentScore:
    """Score one recorded response against its key."""
    name = key["document"]
    result: Any = response.get("result")    # the validator checks its shape
    try:
        out = validate_statement(result)
    except StatementShapeError as exc:
        raise EvalError(f"{name}: the validator cannot read the response ({exc})") from exc
    verdicts = _verdicts(out)
    transactions = result["transactions"]
    annotations = response.get("annotations")

    first_position: dict[str, int] = {}
    for position, row in enumerate(transactions, start=1):
        serial = _serial(row)
        if serial is not None:
            first_position.setdefault(serial, position)

    gap_serials = {str(g["serial"]) for g in key["gap_rows"]}
    cells: list[Cell] = []
    rows: list[RowResult] = []
    joined: set[int] = set()    # positions of the extracted rows that a key row scored
    for key_row in key["rows"]:
        serial = str(key_row["serial"])
        position = first_position.get(serial)
        if position is not None:
            joined.add(position)
        extracted = transactions[position - 1] if position is not None else None
        scored = _score_cells(name, key_row, position, extracted, annotations)
        cells.extend(scored)
        verdict, codes = ((Verdict.NOT_EXTRACTED, ()) if position is None
                          else verdicts[position])
        rows.append(RowResult(name, serial, verdict, codes,
                              tuple(c.field for c in scored if not c.correct),
                              is_key_gap=serial in gap_serials))
    for position, row in enumerate(transactions, start=1):
        if position not in joined:
            verdict, codes = verdicts[position]
            rows.append(RowResult(name, _serial(row) or NO_SERIAL, verdict, codes, (),
                                  in_key=False))
    gap = GapCheck(tuple((str(g["serial"]), g["gap_paise"]) for g in key["gap_rows"]),
                   _flagged_gaps(out))
    return DocumentScore(name, key["seed"], key["language"], key["condition"], tuple(cells),
                         tuple(rows), gap, tuple(p.code for p in out.problems))


# --------------------------------------------------------------------------
# The folders
# --------------------------------------------------------------------------

def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:    # ValueError: bad JSON or bad UTF-8
        raise EvalError(f"{path.name}: cannot read it ({type(exc).__name__})") from exc
    if not isinstance(data, dict):
        raise EvalError(f"{path.name}: expected a JSON object")
    return data


def _read_key(path: Path) -> dict[str, Any]:
    key = _read_json(path)
    name = path.name.removesuffix(KEY_SUFFIX)
    if (key.get("document") != name or key.get("language") not in LANGUAGES
            or key.get("condition") not in CONDITIONS or not isinstance(key.get("seed"), int)):
        raise EvalError(f"{path.name}: not the key of {name}, or an unknown language, "
                        "condition or seed")
    for label, names in (("rows", _KEY_ROW_NAMES), ("gap_rows", _GAP_ROW_NAMES)):
        entries = key.get(label)
        if not isinstance(entries, list):
            raise EvalError(f"{path.name}: {label} is not a list")
        if label == "rows" and not entries:
            raise EvalError(f"{path.name}: the key has no rows to score")
        for entry in entries:
            _require(f"{path.name} {label}", entry, names)
    return key


def _order(key: Mapping[str, Any]) -> tuple[int, int, int]:
    return key["seed"], LANGUAGES.index(key["language"]), CONDITIONS.index(key["condition"])


def evaluate(corpus_dir: Path, responses_dir: Path) -> Evaluation:
    """Score every recorded response that has a key."""
    key_paths = sorted(corpus_dir.glob(f"*{KEY_SUFFIX}")) if corpus_dir.is_dir() else []
    if not key_paths:
        raise EvalError(f"no answer keys in {corpus_dir}; build them with the corpus command")
    keys = sorted((_read_key(p) for p in key_paths), key=_order)
    known = {key["document"] for key in keys}
    saved = sorted(responses_dir.glob(f"*{RESPONSE_SUFFIX}")) if responses_dir.is_dir() else []
    for path in saved:
        if path.name.removesuffix(RESPONSE_SUFFIX) not in known:
            raise EvalError(f"{path.name}: a response with no answer key in {corpus_dir}")
    if not saved:
        raise EvalError(f"no recorded responses in {responses_dir}; nothing to score")
    scores: list[DocumentScore] = []
    missing: list[str] = []
    for key in keys:
        path = responses_dir / f"{key['document']}{RESPONSE_SUFFIX}"
        if path.exists():
            scores.append(score_document(key, _read_json(path)))
        else:
            missing.append(key["document"])
    return Evaluation(tuple(scores), tuple(missing))
