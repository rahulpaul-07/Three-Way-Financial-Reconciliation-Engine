"""
Offline tests for the markdown report (src/docai/evaluate_report.py).

The report is built from scored documents (evalcase.py), so each test damages a
perfect response in one way and reads the sentence or table row that must follow.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from evalcase import damaged, make_key, make_response  # noqa: E402

from docai.evaluate import Evaluation, score_document  # noqa: E402
from docai.evaluate_report import format_report, quote  # noqa: E402


def report(*responses: dict[str, Any] | None, not_recorded: tuple[str, ...] = (),
           **key_kwargs: Any) -> str:
    """The report for one document (or one per response), keyed seed1_en_clean by default."""
    keys = [make_key(**key_kwargs)] if len(responses) <= 1 else [
        make_key(f"seed{i}_en_clean", seed=i) for i in range(1, len(responses) + 1)]
    scores = [score_document(key, response if response is not None else make_response(key))
              for key, response in zip(keys, responses or (None,), strict=True)]
    return format_report(Evaluation(tuple(scores), not_recorded))


def lines_with(text: str, start: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith(start)]


def section(text: str, heading: str) -> str:
    """The text from `heading` to the next level-2 heading."""
    body = text.split(heading, 1)[1]
    return body.split("\n## ", 1)[0]


# --------------------------------------------------------------------------
# Quoting what the extractor said
# --------------------------------------------------------------------------

def test_quote_shows_text_as_json_and_keeps_indic_letters():
    assert quote("UPI/BETA") == '"UPI/BETA"'
    assert quote(None) == "null"
    assert quote("अगस्त") == '"अगस्त"'


@pytest.mark.parametrize("hostile, shown", [
    ("\x1b[2J", "\\u001b[2J"),                  # terminal escape
    ("a‮b", "a\\u202eb"),                  # right-to-left override
    ("a​b", "a\\u200bb"),                  # zero-width space
    ("a\U000e0001b", "a\\U000e0001b"),          # tag character, outside the BMP
    ("a\x00b", "a\\u0000b"),
])
def test_quote_escapes_control_and_format_characters(hostile, shown):
    assert shown in quote(hostile)
    assert not any(ord(ch) < 32 or ch in "‮​" for ch in quote(hostile))


def test_quote_escapes_a_pipe_so_a_table_cell_cannot_be_split():
    assert quote("a|b") == '"a\\|b"'


def test_quote_truncates_to_its_limit():
    out = quote("x" * 500, limit=20)
    assert len(out) == 20 and out.endswith("...")
    assert quote("short", limit=20) == '"short"'


# --------------------------------------------------------------------------
# A perfect extraction
# --------------------------------------------------------------------------

def test_a_perfect_extraction_says_so_without_overselling():
    text = report()
    assert "Scored 1 of 1 document (4 rows, 24 cells)." in text
    assert "**Silent errors: 0 of 4 rows (0.0%; 95% Wilson interval 0.0% to 49.0%).**" in text
    assert "Cells matching the key: 24 of 24. Rows with a wrong cell: 0 of 4." in text
    assert "Every cell matched the key." in text
    assert "None: every cell matched the key." in text
    assert "No silent errors: every row with a wrong cell was flagged or held back." in text
    assert "**Exact in 1 of 1 document.**" in text
    assert "synthetic" in text and "mildly degraded" in text      # the limits stay in
    assert text.endswith("\n") and not text.endswith("\n\n")


def test_the_accuracy_table_gives_counts_shares_and_wilson_intervals():
    table = section(report(), "## 1. Field accuracy")
    assert "### All documents (1 document, 4 rows)" in table
    assert "| date | 4/4 | 100.0% | 51.0% to 100.0% |" in table
    assert "| all fields | 24/24 | 100.0% | 86.2% to 100.0% |" in table
    for field in ("date", "narration", "ref_no", "debit", "credit", "balance"):
        assert f"| {field} | 4/4 |" in table


def test_the_accuracy_denominators_follow_the_damaged_cells():
    table = section(report(damaged(make_key(), r2={"debit": "2OO.00"})), "## 1. Field accuracy")
    assert "| debit | 3/4 | 75.0% |" in table
    assert "| date | 4/4 | 100.0% |" in table
    assert "| all fields | 23/24 | 95.8% |" in table


def test_only_the_language_and_condition_groups_with_documents_appear():
    key = make_key("seed1_hi_scanned", language="hi", condition="scanned")
    en = make_key("seed1_en_clean")
    out = format_report(Evaluation((score_document(en, make_response(en)),
                                    score_document(key, make_response(key))), ()))
    headings = lines_with(out, "### ")
    assert headings == ["### All documents (2 documents, 8 rows)",
                        "### English, clean (1 document, 4 rows)",
                        "### Hindi, scanned (1 document, 4 rows)"]


# --------------------------------------------------------------------------
# What went wrong
# --------------------------------------------------------------------------

def test_a_wrong_but_well_formed_narration_is_the_headline_silent_error():
    text = report(damaged(make_key(), r2={"narration": "UPI/BETA2"}))
    assert "**Silent errors: 1 of 4 rows (25.0%; 95% Wilson interval 4.6% to 69.9%).**" in text
    assert ('| seed1_en_clean | 2 | narration | "UPI/BETA" | "UPI/BETA2" | accepted clean |'
            in text)
    silent = section(text, "## 4. Silent errors")
    assert "Silent errors by field: narration 1." in silent
    assert "| seed1_en_clean | 2 | narration |" in silent        # a plain serial, not "2" quoted
    assert "No silent errors" not in text
    assert "Every cell matched the key." not in text


def test_a_misread_amount_is_listed_and_shown_as_caught_by_the_chain_check():
    text = report(damaged(make_key(), r4={"debit": "90.00"}))
    assert '| seed1_en_clean | 4 | debit | "100.00" | "90.00" | ' \
           "accepted with a flag (CHAIN_BREAK) |" in text
    silent = section(text, "## 4. Silent errors")
    assert "No silent errors" in silent
    assert "| accepted with a flag | 1 | 1 |" in silent     # row 4 wrong, row 3 the gap
    assert "Rows that were right but flagged or held back: 1; " \
           "1 of them on the key's gap row (expected), 0 false alarms." in silent


def test_a_quarantined_row_is_shown_with_its_reason():
    text = report(damaged(make_key(), r2={"credit": "200.00"}))
    assert "quarantined (BOTH_DEBIT_AND_CREDIT)" in text
    assert "| quarantined | 1 | 0 |" in section(text, "## 4. Silent errors")


def test_a_right_row_that_is_held_back_is_counted_as_a_false_alarm():
    # The cell is the key's own date, but in a form the validator will not read.
    key = make_key()
    key["rows"][0]["date"] = "Aug 1"
    response = make_response(key)
    text = format_report(Evaluation((score_document(key, response),), ()))
    assert "Rows that were right but flagged or held back: 2; " \
           "1 of them on the key's gap row (expected), 1 false alarms." in text


def test_a_missing_row_is_listed_as_not_extracted_with_six_wrong_cells():
    response = make_response(make_key())
    del response["result"]["transactions"][1]
    del response["annotations"]["transactions"][1]
    text = report(response)
    assert len(lines_with(text, "| seed1_en_clean | 2 | ")) == 6
    assert "| seed1_en_clean | 2 | credit | null | (row not extracted) | not extracted |" in text
    assert "| not extracted | 1 | 0 |" in text
    assert "Rows with a wrong cell: 1 of 4." in text
    assert "6 cells had no confidence reported" in text


def test_extracted_rows_with_no_key_row_get_a_table_of_their_own():
    response = make_response(make_key())
    response["result"]["transactions"].append(
        {"serial": "9", "date": "05/08/2026", "narration": "UPI/INVENTED", "ref_no": None,
         "debit": None, "credit": "10.00", "balance": "1,960.00"})
    text = report(response)
    assert "Extracted rows that match no key row" in text
    assert '| seed1_en_clean | "9" | accepted clean |' in text
    assert "**Silent errors: 1 of 5 rows" in text
    assert "| seed1_en_clean | 9 | whole row" not in text
    assert "Silent errors by field: whole row 1." in text


# --------------------------------------------------------------------------
# Gaps
# --------------------------------------------------------------------------

def test_the_gap_table_shows_the_key_the_validator_and_the_other_findings():
    text = report()
    assert "| seed1_en_clean | row 3, 700.00 | row 3, 700.00 | yes | - |" in text


def test_an_extra_chain_break_makes_the_gap_inexact_and_is_reported():
    text = report(damaged(make_key(), r4={"debit": "90.00"}))
    gaps = section(text, "## 3. Gap detection")
    assert "**Exact in 0 of 1 document.**" in gaps
    assert "| seed1_en_clean | row 3, 700.00 | row 3, 700.00; row 4, -10.00 | NO | " \
           "row 4 accepted with a flag (CHAIN_BREAK) |" in gaps


def test_a_gap_that_was_not_flagged_is_shown_as_none():
    response = damaged(make_key(), r3={"balance": "1,350.00"}, r4={"balance": "1,250.00"})
    response["result"]["closing_balance"] = "INR 1,250.00"
    assert "| seed1_en_clean | row 3, 700.00 | none | NO | - |" in report(response)


# --------------------------------------------------------------------------
# Confidence
# --------------------------------------------------------------------------

def test_confidence_one_on_filled_and_zero_on_blank_is_reported_as_blankness():
    conf = section(report(), "## 5. Confidence")
    assert "| right, filled | 19 | 1 x 19 | 1.000 |" in conf     # 24 cells, 5 of them blank
    assert "| right, blank | 5 | 0 x 5 | 0.000 |" in conf
    assert "| wrong, filled | 0 | - | - |" in conf
    assert "There are no right and wrong filled cells to compare." in conf
    assert "here confidence tells whether a cell has text in it, not whether the text is right." \
        in conf


def test_the_same_confidence_on_right_and_wrong_cells_is_reported_as_no_signal():
    conf = section(report(damaged(make_key(), r2={"narration": "UPI/BETA2"})),
                   "## 5. Confidence")
    assert "| wrong, filled | 1 | 1 x 1 | 1.000 |" in conf
    assert "Every filled cell, right or wrong, carries the same confidence (1). " \
           "Confidence did not separate the wrong cells from the right ones." in conf


def test_a_confidence_that_differs_is_reported_with_its_means_and_a_caution():
    response = damaged(make_key(), r2={"narration": "UPI/BETA2"})
    response["annotations"]["transactions"][1]["narration"]["confidence"] = 0.4
    conf = section(report(response), "## 5. Confidence")
    assert "Confidence differs: mean 1.000 on right filled cells against 0.400 on " \
           "1 wrong filled cell." in conf
    assert "not a calibrated signal" in conf


def test_a_confidence_below_one_is_printed_as_stored_like_the_milestone_1_probe():
    # The probe reported one value, 0.9668, on every filled cell and 0 on every blank one.
    response = make_response(make_key())
    for note in response["annotations"]["transactions"]:
        for field in note.values():
            if field["confidence"]:
                field["confidence"] = 0.9668
    conf = section(report(response), "## 5. Confidence")
    assert "| right, filled | 19 | 0.9668 x 19 | 0.967 |" in conf
    assert "| right, blank | 5 | 0 x 5 | 0.000 |" in conf
    assert "(0 against 0.9668)" in conf


def test_two_confidences_that_differ_in_the_eighth_digit_do_not_print_alike():
    response = damaged(make_key(), r2={"narration": "UPI/BETA2"})
    response["annotations"]["transactions"][1]["narration"]["confidence"] = 0.99999999
    conf = section(report(response), "## 5. Confidence")
    assert "| right, filled | 18 | 1 x 18 | 1.000 |" in conf
    assert "| wrong, filled | 1 | 0.99999999 x 1 | 1.000 |" in conf
    assert "Confidence differs" in conf
    assert "carries the same confidence" not in conf


def test_the_confidence_section_says_which_cells_it_covers():
    conf = section(report(), "## 5. Confidence")
    assert "six scored fields of each transaction row" in conf
    assert "opening and closing balances carry a confidence too; they are not scored" in conf


def test_only_wrong_cells_with_a_confidence_do_not_crash_the_reading():
    # Only the wrong cell has an annotation, so there is no right cell to compare it with.
    response = damaged(make_key(), r2={"narration": "UPI/BETA2"})
    response["annotations"] = {"transactions": [{}, {"narration": {"confidence": 0.4}}, {}, {}]}
    conf = section(report(response), "## 5. Confidence")
    assert "There are no right and wrong filled cells to compare." in conf
    assert "23 cells had no confidence reported" in conf


def test_a_response_with_no_annotations_says_how_many_cells_had_none():
    response = make_response(make_key())
    del response["annotations"]
    conf = section(report(response), "## 5. Confidence")
    assert "24 cells had no confidence reported" in conf
    assert "| right, filled | 0 | - | - |" in conf


# --------------------------------------------------------------------------
# What the report says it did not score
# --------------------------------------------------------------------------

def test_a_document_with_no_saved_response_is_named_up_front():
    text = report(not_recorded=("seed1_bn_clean", "seed2_bn_clean"))
    assert "Scored 1 of 3 documents (4 rows, 24 cells)." in text
    assert "**Not scored, no saved response:** seed1_bn_clean, seed2_bn_clean." in text
    assert "Not scored" not in report()


def test_the_limits_count_the_statements_languages_and_conditions_in_the_run():
    keys = [make_key("seed1_en_clean"), make_key("seed1_hi_clean", language="hi"),
            make_key("seed1_hi_scanned", language="hi", condition="scanned"),
            make_key("seed2_en_clean", seed=2)]
    scores = tuple(score_document(k, make_response(k)) for k in keys)
    limits = section(format_report(Evaluation(scores, ())), "## Limits of this evaluation")
    assert "The 4 documents are 2 statements rendered in 2 languages and 2 conditions" in limits
    assert "narrower than they should be" in limits


# --------------------------------------------------------------------------
# Text from the extractor cannot break the report
# --------------------------------------------------------------------------

def test_a_hostile_narration_cannot_inject_a_control_character_or_split_a_table_row():
    hostile = "x\x1b[31m | evil | ‮\n| fake | row |"
    text = report(damaged(make_key(), r2={"narration": hostile}))
    assert "\x1b" not in text and "‮" not in text
    row = lines_with(text, "| seed1_en_clean | 2 | narration |")
    assert len(row) == 1
    assert row[0].replace("\\|", "").count("|") == 7             # six columns, seven bars
    assert "\n| fake" not in text


def test_a_hostile_serial_on_an_invented_row_is_quoted():
    response = make_response(make_key())
    response["result"]["transactions"].append(
        {"serial": "9\x1b[2J|x", "date": "05/08/2026", "narration": "n", "ref_no": None,
         "debit": None, "credit": "10.00", "balance": "1,960.00"})
    text = report(response)
    assert "\x1b" not in text
    assert '| seed1_en_clean | "9\\u001b[2J\\|x" | accepted clean |' in text
