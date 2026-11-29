"""
The markdown report for an Evaluation (src/docai/evaluate.py).

Plain text with pipe tables, so the same string is printed on the console and saved
as a file. Values that came from the extractor are untrusted text: they are shown as
JSON strings with control and format characters escaped, and a pipe is escaped so a
cell cannot break a table.
"""

from __future__ import annotations

import json
import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence

from docai.corpus import CONDITIONS
from docai.evaluate import (
    FIELDS,
    Cell,
    DocumentScore,
    Evaluation,
    RowResult,
    Tally,
    Verdict,
    tally_cells,
    wilson_interval,
)
from docai.render import LANGUAGES, format_inr

LANGUAGE_NAMES = {"en": "English", "hi": "Hindi", "bn": "Bengali"}
_ECHO_CHARS = 120
NOT_EXTRACTED_TEXT = "(row not extracted)"


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _escape(ch: str) -> str:
    if not unicodedata.category(ch).startswith("C"):
        return ch
    return f"\\u{ord(ch):04x}" if ord(ch) <= 0xFFFF else f"\\U{ord(ch):08x}"


def quote(value: object, limit: int = _ECHO_CHARS) -> str:
    """A value as JSON text, safe to print and to put in a table cell."""
    text = "".join(_escape(ch) for ch in json.dumps(value, ensure_ascii=False))
    if len(text) > limit:
        text = text[:limit - 3] + "..."
    return text.replace("|", "\\|")


def _pct(fraction: float) -> str:
    return f"{100 * fraction:.1f}%"


def _share(tally: Tally) -> list[str]:
    low, high = tally.interval
    return [f"{tally.correct}/{tally.n}", _pct(tally.correct / tally.n),
            f"{_pct(low)} to {_pct(high)}"]


def _exact(value: float) -> str:
    """A confidence as stored: 1 for 1.0, otherwise the shortest text that reads back as the
    same number. Never rounded, so two different confidences cannot print alike."""
    return str(int(value)) if value.is_integer() else repr(value)


def _money(paise: int) -> str:
    return ("-" if paise < 0 else "") + format_inr(abs(paise))


def _table(headers: Sequence[str], rows: Iterable[Sequence[str]]) -> list[str]:
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return lines


def _label(language: str, condition: str) -> str:
    return f"{LANGUAGE_NAMES.get(language, language)}, {condition}"


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _serial_text(row: RowResult) -> str:
    """A key row's serial comes from the key; any other came from the extractor."""
    return row.serial if row.in_key else quote(row.serial)


def _verdict_text(row: RowResult) -> str:
    codes = f" ({', '.join(c.value for c in row.codes)})" if row.codes else ""
    return row.verdict.value + codes


def _groups(scores: Sequence[DocumentScore]) -> list[tuple[str, str, list[DocumentScore]]]:
    """The language x condition cells that have documents, in corpus order."""
    found = []
    for language in LANGUAGES:
        for condition in CONDITIONS:
            members = [s for s in scores if s.language == language and s.condition == condition]
            if members:
                found.append((language, condition, members))
    return found


def _cells_of(scores: Iterable[DocumentScore]) -> list[Cell]:
    return [cell for score in scores for cell in score.cells]


def _rows_of(scores: Iterable[DocumentScore]) -> list[RowResult]:
    return [row for score in scores for row in score.rows]


# --------------------------------------------------------------------------
# Sections
# --------------------------------------------------------------------------

def _silent_sentence(rows: Sequence[RowResult]) -> str:
    silent = sum(1 for r in rows if r.is_silent)
    low, high = wilson_interval(silent, len(rows))
    return (f"**Silent errors: {silent} of {_count(len(rows), 'row')} "
            f"({_pct(silent / len(rows))}; 95% Wilson interval {_pct(low)} to {_pct(high)}).** "
            "A silent error is a row with a wrong cell that the validator accepted with no flag.")


def _headline(scores: Sequence[DocumentScore]) -> list[str]:
    rows = _rows_of(scores)
    wrong = sum(1 for r in rows if r.is_wrong)
    cells = tally_cells(_cells_of(scores))
    lines = [_silent_sentence(rows),
             f"Cells matching the key: {cells.correct} of {cells.n}. "
             f"Rows with a wrong cell: {wrong} of {len(rows)}."]
    if not wrong:
        lines.append("Every cell matched the key.")
    return lines


def _accuracy(scores: Sequence[DocumentScore]) -> list[str]:
    lines = ["## 1. Field accuracy", "",
             "Share of cells that match the key exactly (amounts compared as paise), with the "
             "95% Wilson score interval.", ""]
    blocks = [("All documents", list(scores))]
    blocks += [(_label(language, condition), members)
               for language, condition, members in _groups(scores)]
    for title, members in blocks:
        cells = _cells_of(members)
        rows_in_group = len(cells) // len(FIELDS)
        lines += [f"### {title} ({_count(len(members), 'document')}, "
                  f"{_count(rows_in_group, 'row')})", ""]
        table = []
        for field in (*FIELDS, None):
            wanted = cells if field is None else [c for c in cells if c.field == field]
            table.append([field or "all fields", *_share(tally_cells(wanted))])
        lines += _table(["Field", "Correct", "Share", "95% interval"], table) + [""]
    return lines


def _mismatches(scores: Sequence[DocumentScore]) -> list[str]:
    verdicts = {(r.document, r.serial): r for r in _rows_of(scores) if r.in_key}
    wrong = [c for c in _cells_of(scores) if not c.correct]
    lines = ["## 2. Mismatched cells", ""]
    if not wrong:
        lines += ["None: every cell matched the key.", ""]
    else:
        lines += [f"{_count(len(wrong), 'cell')} differ from the key. null is a blank cell.", ""]
        table = [[c.document, c.serial, c.field, quote(c.key),
                  quote(c.extracted) if c.row_found else NOT_EXTRACTED_TEXT,
                  _verdict_text(verdicts[(c.document, c.serial)])] for c in wrong]
        lines += _table(["File", "Serial", "Field", "Key", "Extracted", "Validator"], table)
        lines.append("")
    extra = [r for r in _rows_of(scores) if not r.in_key]
    if extra:
        lines += ["Extracted rows that match no key row (an invented or repeated serial):", ""]
        lines += _table(["File", "Serial", "Validator"],
                        [[r.document, _serial_text(r), _verdict_text(r)] for r in extra])
        lines.append("")
    return lines


def _gap_cell(entries: Sequence[tuple[str, int]]) -> str:
    return "; ".join(f"row {serial}, {_money(paise)}" for serial, paise in entries) or "none"


def _other_findings(score: DocumentScore) -> str:
    notes = [f"row {r.serial} {_verdict_text(r)}" for r in score.rows
             if not r.is_key_gap and (r.codes or r.verdict is Verdict.NOT_EXTRACTED)]
    notes += [f"statement {code.value}" for code in score.problems]
    return "; ".join(notes) or "-"


def _gaps(scores: Sequence[DocumentScore]) -> list[str]:
    exact = sum(1 for s in scores if s.gap.exact)
    lines = ["## 3. Gap detection", "",
             "Each statement is missing one line, so one row must be flagged with the size of "
             "the missing amount. Exact means the validator raised a chain break on the key's "
             "row, for the key's amount, and on no other row.", "",
             f"**Exact in {exact} of {_count(len(scores), 'document')}.**", ""]
    table = [[s.name, _gap_cell(s.gap.expected), _gap_cell(s.gap.flagged),
              "yes" if s.gap.exact else "NO", _other_findings(s)] for s in scores]
    return lines + _table(["Document", "Key gap", "Validator flagged", "Exact",
                           "Other findings"], table) + [""]


def _silent(scores: Sequence[DocumentScore]) -> list[str]:
    rows = _rows_of(scores)
    lines = ["## 4. Silent errors", "", _silent_sentence(rows), ""]
    table = []
    for verdict in Verdict:
        of_verdict = [r for r in rows if r.verdict is verdict]
        table.append([verdict.value, str(sum(1 for r in of_verdict if r.is_wrong)),
                      str(sum(1 for r in of_verdict if not r.is_wrong))])
    lines += ["What the validator did with each row:", ""]
    lines += _table(["Validator verdict", "Rows with a wrong cell", "Rows with every cell right"],
                    table) + [""]
    silent = [r for r in rows if r.is_silent]
    if silent:
        by_field = Counter(f for r in silent for f in (r.wrong_fields or ("whole row",)))
        lines.append("Silent errors by field: "
                     + ", ".join(f"{field} {n}" for field, n in by_field.items()) + ".")
        lines += ["", *_table(["File", "Serial", "Wrong fields"],
                              [[r.document, _serial_text(r), ", ".join(r.wrong_fields) or "-"]
                               for r in silent])]
    else:
        lines.append("No silent errors: every row with a wrong cell was flagged or held back.")
    lines.append("")
    held_right = [r for r in rows if not r.is_wrong
                  and r.verdict in (Verdict.FLAGGED, Verdict.QUARANTINED)]
    expected = sum(1 for r in held_right if r.is_key_gap and r.verdict is Verdict.FLAGGED)
    lines.append(f"Rows that were right but flagged or held back: {len(held_right)}; "
                 f"{expected} of them on the key's gap row (expected), "
                 f"{len(held_right) - expected} false alarms.")
    return lines + [""]


def _confidence_group(title: str, cells: Sequence[Cell]) -> list[str]:
    values = Counter(c.confidence for c in cells)
    spread = ", ".join(f"{_exact(value)} x {n}" for value, n in sorted(values.items()))
    mean = sum(c.confidence for c in cells) / len(cells) if cells else None
    return [title, str(len(cells)), spread or "-", "-" if mean is None else f"{mean:.3f}"]


def _confidence_reading(correct: Sequence[Cell], wrong: Sequence[Cell]) -> str:
    if not wrong or not correct:
        return "There are no right and wrong filled cells to compare."
    right_values = {c.confidence for c in correct}
    wrong_values = {c.confidence for c in wrong}
    if len(right_values) == 1 and wrong_values == right_values:
        (only,) = right_values
        return (f"Every filled cell, right or wrong, carries the same confidence ({_exact(only)}). "
                "Confidence did not separate the wrong cells from the right ones.")
    right_mean = sum(c.confidence for c in correct if c.confidence is not None) / len(correct)
    wrong_mean = sum(c.confidence for c in wrong if c.confidence is not None) / len(wrong)
    return (f"Confidence differs: mean {right_mean:.3f} on right filled cells against "
            f"{wrong_mean:.3f} on {_count(len(wrong), 'wrong filled cell')}. "
            "That is an observation on a handful of cells, not a calibrated signal.")


def _blank_reading(filled: Sequence[Cell], blank: Sequence[Cell]) -> str | None:
    filled_values = {c.confidence for c in filled}
    blank_values = {c.confidence for c in blank}
    if not filled_values or not blank_values or filled_values & blank_values:
        return None
    return ("Blank cells and filled cells carry different confidences "
            f"({', '.join(_exact(v) for v in sorted(blank_values) if v is not None)} against "
            f"{', '.join(_exact(v) for v in sorted(filled_values) if v is not None)}): "
            "here confidence tells whether a cell has text in it, not whether the text is right.")


def _confidence(scores: Sequence[DocumentScore]) -> list[str]:
    cells = _cells_of(scores)
    reported = [c for c in cells if c.confidence is not None]
    groups = {
        "right, filled": [c for c in reported if c.correct and c.filled],
        "right, blank": [c for c in reported if c.correct and not c.filled],
        "wrong, filled": [c for c in reported if not c.correct and c.filled],
        "wrong, blank": [c for c in reported if not c.correct and not c.filled],
    }
    lines = ["## 5. Confidence", "",
             "Sarvam's per-field confidence on the six scored fields of each transaction row, "
             "for right and wrong cells. A filled cell has text in it; a blank one is null. "
             "The opening and closing balances carry a confidence too; they are not scored "
             "here.", ""]
    lines += _table(["Cells", "Count", "Confidence (value x count)", "Mean"],
                    [_confidence_group(title, group) for title, group in groups.items()])
    lines += ["", _confidence_reading(groups["right, filled"], groups["wrong, filled"])]
    blank_reading = _blank_reading(groups["right, filled"] + groups["wrong, filled"],
                                   groups["right, blank"] + groups["wrong, blank"])
    if blank_reading:
        lines += ["", blank_reading]
    unreported = len(cells) - len(reported)
    if unreported:
        lines.append(f"{_count(unreported, 'cell')} had no confidence reported (row not "
                     "extracted, or no annotation).")
    return lines + [""]


def _limits(scores: Sequence[DocumentScore]) -> list[str]:
    seeds = len({s.seed for s in scores})
    languages = len({s.language for s in scores})
    conditions = len({s.condition for s in scores})
    return [
        "## Limits of this evaluation", "",
        "- The documents are synthetic, generated by this repository from seeded data. The "
        "scanned condition is mildly degraded (a small rotation, uneven lighting, slight "
        "blur, light noise, JPEG compression). Real statements are messier and more varied, "
        "so these numbers do not predict accuracy on them.",
        f"- The {len(scores)} documents are {_count(seeds, 'statement')} rendered in "
        f"{_count(languages, 'language')} and {_count(conditions, 'condition')}, so the same "
        "transactions recur in every group and the cells are not independent draws. The "
        "Wilson intervals treat them as independent, so they are narrower than they should be.",
        "- The validator checks the balance chain, which covers amounts and balances. It cannot "
        "see a wrong date, narration or reference that is still well formed (inferred from how "
        "the check works; section 4 is the evidence). Only a key finds those, and a real "
        "statement has no key.",
        "",
    ]


def format_report(evaluation: Evaluation) -> str:
    """The whole report as markdown."""
    scores = evaluation.scores
    cells = tally_cells(_cells_of(scores))
    total = len(scores) + len(evaluation.not_recorded)
    lines = ["# Extraction scored against the answer keys", "",
             f"Scored {len(scores)} of {_count(total, 'document')} "
             f"({_count(cells.n // len(FIELDS), 'row')}, {_count(cells.n, 'cell')}). "
             "Offline: no API call was made.", ""]
    if evaluation.not_recorded:
        lines += ["**Not scored, no saved response:** " + ", ".join(evaluation.not_recorded)
                  + ".", ""]
    lines += ["## Headline", "", *_headline(scores), ""]
    for section in (_accuracy, _mismatches, _gaps, _silent, _confidence, _limits):
        lines += section(scores)
    return "\n".join(lines).rstrip() + "\n"
