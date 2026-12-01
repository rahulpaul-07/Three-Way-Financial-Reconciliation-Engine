"""
Offline tests for the scoring of recorded responses (src/docai/evaluate.py).

Every test starts from a perfect four-row response (evalcase.py), damages it in one
way, and checks the cell, the row verdict and the gap check that follow. A perfect
response must score perfectly first, or the damaged cases would prove nothing.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from evalcase import (  # noqa: E402
    GAP_PAISE,
    GAP_SERIAL,
    damaged,
    make_key,
    make_response,
    write_document,
)

from docai.evaluate import (  # noqa: E402
    NO_SERIAL,
    DocumentScore,
    EvalError,
    RowResult,
    Tally,
    Verdict,
    evaluate,
    score_document,
    tally_cells,
    wilson_interval,
)
from docai.validate import Code  # noqa: E402


def scored(response: dict[str, Any] | None = None, **key_kwargs: Any) -> DocumentScore:
    key = make_key(**key_kwargs)
    return score_document(key, make_response(key) if response is None else response)


def row(score: DocumentScore, serial: str) -> RowResult:
    return next(r for r in score.rows if r.serial == serial)


def wrong(score: DocumentScore) -> list[tuple[str, str]]:
    return [(c.serial, c.field) for c in score.cells if not c.correct]


# --------------------------------------------------------------------------
# The interval
# --------------------------------------------------------------------------

def test_wilson_matches_the_closed_forms_at_the_ends():
    z2 = 1.96 ** 2
    low, high = wilson_interval(50, 50)
    assert low == pytest.approx(50 / (50 + z2))
    assert high == pytest.approx(1.0)
    low, high = wilson_interval(0, 50)
    assert low == 0.0
    assert high == pytest.approx(z2 / (50 + z2))


def test_wilson_matches_a_textbook_value():
    low, high = wilson_interval(7, 10)
    assert (round(low, 4), round(high, 4)) == (0.3968, 0.8922)


def test_wilson_is_symmetric_and_narrows_with_more_data():
    low, high = wilson_interval(3, 20)
    mirror_low, mirror_high = wilson_interval(17, 20)
    assert (mirror_low, mirror_high) == pytest.approx((1 - high, 1 - low))
    wide = wilson_interval(299, 300)
    narrow = wilson_interval(2990, 3000)
    assert narrow[1] - narrow[0] < wide[1] - wide[0]


@pytest.mark.parametrize("successes, n", [(0, 0), (-1, 5), (6, 5), (1, -3)])
def test_wilson_refuses_impossible_counts(successes, n):
    with pytest.raises(ValueError):
        wilson_interval(successes, n)


# --------------------------------------------------------------------------
# A perfect response
# --------------------------------------------------------------------------

@pytest.mark.parametrize("language", ["en", "hi", "bn"])
def test_a_perfect_response_scores_every_cell_right(language):
    score = scored(language=language)
    assert len(score.cells) == 24
    assert wrong(score) == []
    assert tally_cells(score.cells) == Tally(24, 24)
    assert not any(r.is_wrong or r.is_silent for r in score.rows)
    assert score.problems == ()
    # Rows 1, 2 and 4 are clean only if their dates were read, Hindi and Bengali included.
    assert [r.verdict for r in score.rows] == [
        Verdict.CLEAN, Verdict.CLEAN, Verdict.FLAGGED, Verdict.CLEAN]


def test_the_gap_row_is_flagged_for_the_keys_amount_and_nothing_else_is():
    score = scored()
    assert score.gap.expected == ((GAP_SERIAL, GAP_PAISE),)
    assert score.gap.flagged == ((GAP_SERIAL, GAP_PAISE),)
    assert score.gap.exact
    gap_row = row(score, GAP_SERIAL)
    assert gap_row.is_key_gap and gap_row.codes == (Code.CHAIN_BREAK,)
    assert [r.serial for r in score.rows if r.is_key_gap] == [GAP_SERIAL]


# --------------------------------------------------------------------------
# What counts as a match
# --------------------------------------------------------------------------

def test_text_cells_must_match_exactly():
    key = make_key()
    for field, text in [("narration", "NEFT/ALPHA "), ("narration", "neft/alpha"),
                        ("ref_no", "R1 "), ("date", " 01/08/2026"), ("date", "01/08/2026 ")]:
        score = scored(damaged(key, r1={field: text}))
        assert wrong(score) == [("1", field)], (field, text)


def test_amounts_are_compared_as_paise_not_as_text():
    key = make_key()
    response = damaged(key, r1={"balance": "1500.00"}, r2={"debit": "200.0"},
                       r4={"debit": "100"})
    score = scored(response)
    assert wrong(score) == []


@pytest.mark.parametrize("field, text", [("balance", "1,500.01"), ("balance", "1,501.00"),
                                         ("balance", "15,000.00"), ("debit", "2OO.00"),
                                         ("debit", "200.001"), ("debit", "-200.00")])
def test_an_amount_that_differs_by_a_paise_or_cannot_be_read_is_wrong(field, text):
    serial = "1" if field == "balance" else "2"
    score = scored(damaged(make_key(), **{f"r{serial}": {field: text}}))
    assert (serial, field) in wrong(score)


def test_null_and_empty_string_both_mean_blank():
    response = damaged(make_key(), r2={"ref_no": "", "credit": ""}, r1={"debit": ""},
                       r4={"credit": None, "ref_no": "R4"})
    assert wrong(scored(response)) == []


def test_a_blank_where_the_key_has_a_value_is_wrong():
    score = scored(damaged(make_key(), r1={"ref_no": None, "credit": ""}))
    assert wrong(score) == [("1", "ref_no"), ("1", "credit")]


@pytest.mark.parametrize("field, value", [("credit", "0.00"), ("credit", "200.00"),
                                          ("ref_no", "x"), ("debit", "0")])
def test_a_value_where_the_key_is_blank_is_wrong(field, value):
    # Row 2 has no credit and no reference; row 1 has no debit.
    serial = "1" if field == "debit" else "2"
    score = scored(damaged(make_key(), **{f"r{serial}": {field: value}}))
    assert (serial, field) in wrong(score)


@pytest.mark.parametrize("field, value", [("narration", 5), ("debit", 200), ("balance", 1300.0),
                                          ("date", None)])
def test_a_value_that_is_not_text_is_wrong(field, value):
    score = scored(damaged(make_key(), r2={field: value}))
    assert wrong(score) == [("2", field)]


def test_rows_are_joined_by_serial_not_by_position():
    response = make_response(make_key())
    rows = response["result"]["transactions"]
    rows[0], rows[1] = rows[1], rows[0]             # printed out of order
    assert wrong(scored(response)) == []


def test_a_serial_with_spaces_still_joins():
    assert wrong(scored(damaged(make_key(), r2={"serial": " 2 "}))) == []


# --------------------------------------------------------------------------
# Rows, verdicts and silent errors
# --------------------------------------------------------------------------

@pytest.mark.parametrize("field, text", [("narration", "UPI/BETA2"), ("date", "03/08/2026"),
                                         ("ref_no", "R9")])
def test_a_wrong_but_well_formed_text_cell_is_a_silent_error(field, text):
    score = scored(damaged(make_key(), r2={field: text}))
    bad = row(score, "2")
    assert bad.verdict is Verdict.CLEAN and bad.wrong_fields == (field,)
    assert bad.is_wrong and bad.is_silent
    assert [r.serial for r in score.rows if r.is_silent] == ["2"]


def test_a_misread_amount_is_wrong_but_flagged_so_it_is_not_silent():
    # Row 4 reads 90.00 where 100.00 is printed, and its balance is right: the chain breaks.
    score = scored(damaged(make_key(), r4={"debit": "90.00"}))
    bad = row(score, "4")
    assert bad.wrong_fields == ("debit",)
    assert bad.verdict is Verdict.FLAGGED and not bad.is_silent
    assert bad.codes == (Code.CHAIN_BREAK,)


def test_an_extra_chain_break_makes_the_gap_check_inexact():
    score = scored(damaged(make_key(), r4={"debit": "90.00"}))
    assert (GAP_SERIAL, GAP_PAISE) in score.gap.flagged
    assert ("4", -1_000) in score.gap.flagged       # stated minus expected, as signed
    assert not score.gap.exact


def test_a_phantom_credit_is_wrong_and_quarantined():
    score = scored(damaged(make_key(), r2={"credit": "200.00"}))
    bad = row(score, "2")
    assert bad.wrong_fields == ("credit",)
    assert bad.verdict is Verdict.QUARANTINED and not bad.is_silent
    assert Code.BOTH_DEBIT_AND_CREDIT in bad.codes
    assert score.gap.exact


def test_an_unreadable_amount_is_quarantined_not_silent():
    score = scored(damaged(make_key(), r2={"debit": "2OO.00"}))
    bad = row(score, "2")
    assert bad.verdict is Verdict.QUARANTINED and bad.wrong_fields == ("debit",)
    assert not bad.is_silent


def test_a_correct_row_that_is_held_back_is_not_marked_wrong():
    # An unreadable date in the key's own form: the cell is wrong, the row is held back.
    score = scored(damaged(make_key(), r1={"date": "Aug 1"}))
    assert row(score, "1").verdict is Verdict.QUARANTINED
    assert wrong(score) == [("1", "date")]


def test_a_missing_row_has_all_six_cells_wrong_even_the_blank_ones():
    response = make_response(make_key())
    del response["result"]["transactions"][1]       # row 2: no reference, no credit
    del response["annotations"]["transactions"][1]
    score = scored(response)
    lost = [c for c in score.cells if c.serial == "2"]
    assert len(lost) == 6 and not any(c.correct or c.row_found for c in lost)
    assert all(c.confidence is None for c in lost)
    gone = row(score, "2")
    assert gone.verdict is Verdict.NOT_EXTRACTED and gone.is_wrong and not gone.is_silent
    assert len(gone.wrong_fields) == 6
    # Row 3 now looks 500.00 high, not 700.00: the gap is seen, with the wrong amount.
    assert score.gap.flagged == ((GAP_SERIAL, 50_000),)
    assert not score.gap.exact


def test_an_extracted_row_with_no_key_row_is_a_wrong_row_of_its_own():
    response = make_response(make_key())
    response["result"]["transactions"].append(
        {"serial": "9", "date": "05/08/2026", "narration": "UPI/INVENTED", "ref_no": None,
         "debit": None, "credit": "10.00", "balance": "1,960.00"})
    score = scored(response)
    assert len(score.cells) == 24 and wrong(score) == []     # nothing in the key to score it by
    extra = row(score, "9")
    assert not extra.in_key and extra.is_wrong and extra.is_silent
    assert extra.verdict is Verdict.CLEAN


def test_a_repeated_serial_scores_the_first_and_carries_the_second_as_extra():
    response = make_response(make_key())
    again = dict(response["result"]["transactions"][3], narration="NEFT/DELTA AGAIN")
    response["result"]["transactions"].append(again)
    score = scored(response)
    assert wrong(score) == []
    assert [r.serial for r in score.rows if not r.in_key] == ["4"]


def test_a_row_without_a_serial_cannot_join_and_is_carried_as_extra():
    response = make_response(make_key())
    response["result"]["transactions"].append({"narration": "no serial"})
    response["result"]["transactions"].append("not even an object")
    score = scored(response)
    extras = [r for r in score.rows if not r.in_key]
    assert [r.serial for r in extras] == [NO_SERIAL, NO_SERIAL]
    assert all(r.verdict is Verdict.QUARANTINED for r in extras)
    assert wrong(score) == []


def test_a_statement_without_the_gap_flag_fails_the_gap_check():
    # The statement is chained straight through: nothing is missing, so nothing is flagged.
    response = damaged(make_key(), r3={"balance": "1,350.00"}, r4={"balance": "1,250.00"})
    response["result"]["closing_balance"] = "INR 1,250.00"
    score = scored(response)
    assert score.gap.flagged == () and score.gap.expected == ((GAP_SERIAL, GAP_PAISE),)
    assert not score.gap.exact


# --------------------------------------------------------------------------
# Confidence
# --------------------------------------------------------------------------

def confidences(score: DocumentScore, serial: str) -> dict[str, float | None]:
    return {c.field: c.confidence for c in score.cells if c.serial == serial}


def test_confidence_is_taken_from_the_same_row_and_field():
    response = make_response(make_key())
    response["annotations"]["transactions"][1]["narration"]["confidence"] = 0.4
    score = scored(response)
    assert confidences(score, "2") == {"date": 1, "narration": 0.4, "ref_no": 0,
                                       "debit": 1, "credit": 0, "balance": 1}
    assert confidences(score, "1")["narration"] == 1


def test_a_cell_is_filled_when_the_extractor_put_something_in_it():
    score = scored()
    filled = {(c.serial, c.field) for c in score.cells if c.filled}
    assert ("2", "ref_no") not in filled and ("2", "credit") not in filled
    assert ("2", "debit") in filled and ("1", "ref_no") in filled


@pytest.mark.parametrize("annotations", [
    None, {}, {"transactions": None}, {"transactions": []}, {"transactions": [None] * 4},
    {"transactions": [{}] * 4}, {"transactions": [{"narration": "x"}] * 4},
    {"transactions": [{"narration": {"confidence": True}}] * 4},
    {"transactions": [{"narration": {"confidence": "high"}}] * 4},
    "not an object",
])
def test_a_missing_or_malformed_annotation_gives_no_confidence(annotations):
    response = make_response(make_key())
    response["annotations"] = annotations
    score = scored(response)
    assert all(c.confidence is None for c in score.cells if c.field == "narration")
    assert wrong(score) == []


def test_annotations_shorter_than_the_rows_leave_the_last_rows_without_confidence():
    response = make_response(make_key())
    del response["annotations"]["transactions"][3:]
    score = scored(response)
    assert confidences(score, "3")["narration"] == 1
    assert set(confidences(score, "4").values()) == {None}


def test_a_response_with_no_annotations_key_still_scores():
    response = make_response(make_key())
    del response["annotations"]
    assert wrong(scored(response)) == []


# --------------------------------------------------------------------------
# A response the validator cannot read
# --------------------------------------------------------------------------

@pytest.mark.parametrize("result", [None, "text", [], {}, {"transactions": "x"}])
def test_a_response_the_validator_cannot_read_is_an_error_naming_the_document(result):
    response = make_response(make_key())
    response["result"] = result
    with pytest.raises(EvalError, match="seed1_en_clean"):
        scored(response)


# --------------------------------------------------------------------------
# The folders
# --------------------------------------------------------------------------

def test_evaluate_scores_in_corpus_order_and_lists_what_was_not_recorded(tmp_path):
    corpus, responses = tmp_path / "corpus", tmp_path / "responses"
    # Corpus order is seed, then en/hi/bn, then clean/scanned: not the order of the file names,
    # which would put bn first and scanned after clean only by luck.
    order = [("seed2_en_scanned", 2, "en", "scanned"), ("seed1_bn_scanned", 1, "bn", "scanned"),
             ("seed1_hi_clean", 1, "hi", "clean"), ("seed1_en_scanned", 1, "en", "scanned"),
             ("seed1_en_clean", 1, "en", "clean"), ("seed1_bn_clean", 1, "bn", "clean")]
    for name, seed, language, condition in order:
        key = make_key(name, seed=seed, language=language, condition=condition)
        write_document(corpus, None if name == "seed1_bn_clean" else responses, key)
    found = evaluate(corpus, responses)
    assert [s.name for s in found.scores] == ["seed1_en_clean", "seed1_en_scanned",
                                              "seed1_hi_clean", "seed1_bn_scanned",
                                              "seed2_en_scanned"]
    assert found.not_recorded == ("seed1_bn_clean",)
    assert all(tally_cells(s.cells) == Tally(24, 24) for s in found.scores)


def test_evaluate_reads_the_files_that_the_commands_write(tmp_path):
    corpus, responses = tmp_path / "corpus", tmp_path / "responses"
    key = make_key("seed1_hi_scanned", language="hi", condition="scanned")
    write_document(corpus, responses, key, damaged(key, r2={"narration": "UPI/अ"}))
    (score,) = evaluate(corpus, responses).scores
    assert wrong(score) == [("2", "narration")]


def folder_case(tmp_path: Path, **overrides: Any) -> tuple[Path, Path]:
    corpus, responses = tmp_path / "corpus", tmp_path / "responses"
    write_document(corpus, responses, make_key())
    return corpus, responses


def test_no_keys_is_an_error(tmp_path):
    (tmp_path / "corpus").mkdir()
    with pytest.raises(EvalError, match="no answer keys"):
        evaluate(tmp_path / "corpus", tmp_path / "responses")
    with pytest.raises(EvalError, match="no answer keys"):
        evaluate(tmp_path / "missing", tmp_path / "responses")


def test_no_responses_is_an_error(tmp_path):
    corpus = tmp_path / "corpus"
    write_document(corpus, None, make_key())
    with pytest.raises(EvalError, match="no recorded responses"):
        evaluate(corpus, tmp_path / "responses")
    (tmp_path / "responses").mkdir()
    with pytest.raises(EvalError, match="no recorded responses"):
        evaluate(corpus, tmp_path / "responses")


def test_a_response_with_no_key_is_an_error_not_skipped(tmp_path):
    corpus, responses = folder_case(tmp_path)
    (responses / "seed9_en_clean.response.json").write_text("{}", encoding="utf-8")
    with pytest.raises(EvalError, match="seed9_en_clean.response.json: a response with no"):
        evaluate(corpus, responses)


def test_a_corrupt_response_is_an_error_that_names_the_file_not_its_contents(tmp_path):
    corpus, responses = folder_case(tmp_path)
    path = responses / "seed1_en_clean.response.json"
    path.write_text("{ secret-looking text", encoding="utf-8")
    with pytest.raises(EvalError) as err:
        evaluate(corpus, responses)
    assert "seed1_en_clean.response.json" in str(err.value)
    assert "secret-looking" not in str(err.value)
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(EvalError, match="cannot read"):
        evaluate(corpus, responses)
    path.write_text(json.dumps([1, 2]), encoding="utf-8")
    with pytest.raises(EvalError, match="expected a JSON object"):
        evaluate(corpus, responses)


@pytest.mark.parametrize("damage", [
    lambda k: k.update(document="seed1_en_other"),
    lambda k: k.update(language="fr"),
    lambda k: k.update(condition="blurry"),
    lambda k: k.update(seed="one"),
    lambda k: k.update(rows="none"),
    lambda k: k.update(rows=[]),
    lambda k: k["rows"][0].pop("balance_paise"),
    lambda k: k["rows"].append(7),
    lambda k: k.update(gap_rows=[{"serial": 3}]),
    lambda k: k.pop("gap_rows"),
])
def test_a_key_that_is_not_a_key_is_an_error_naming_the_file(tmp_path, damage):
    corpus, responses = tmp_path / "corpus", tmp_path / "responses"
    key = make_key()
    write_document(corpus, responses, key)
    damage(key)
    (corpus / "seed1_en_clean.key.json").write_text(json.dumps(key), encoding="utf-8")
    with pytest.raises(EvalError, match="seed1_en_clean.key.json"):
        evaluate(corpus, responses)
