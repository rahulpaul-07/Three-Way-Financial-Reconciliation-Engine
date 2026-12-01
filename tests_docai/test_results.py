"""
The committed run in results/docai: 18 recorded Sarvam responses, their 18 answer keys and
the report scored from them.

These tests keep that folder honest. The report must be exactly what the scoring code prints
for the files beside it, so a change to the scorer that moves a number fails here until the
report is regenerated (python scripts/docai_cli.py eval, from a clone with no .docai folder).
And no credential may be committed with a response.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT =Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from docai.evaluate import evaluate  # noqa: E402
from docai.evaluate_report import format_report  # noqa: E402

RESULTS = ROOT / "results" / "docai"
KEYS = RESULTS / "keys"
RESPONSES = RESULTS / "responses"

# What a response or an answer key must never carry: the key of the API, or a request header.
# \bsk_ so that an ordinary word ending in "sk" (task_id) is not mistaken for a key.
CREDENTIAL = re.compile(
    r'\bsk_[a-z0-9]|api-subscription-key|authorization|bearer|"headers?"|"token"|"api_?key"',
    re.IGNORECASE)


def test_every_answer_key_has_its_recorded_response_and_all_18_are_scored():
    keys = {p.name.removesuffix(".key.json") for p in KEYS.glob("*.key.json")}
    responses = {p.name.removesuffix(".response.json") for p in RESPONSES.glob("*.response.json")}
    assert len(keys) == 18
    assert keys == responses

    evaluation = evaluate(KEYS, RESPONSES)
    assert len(evaluation.scores) == 18
    assert evaluation.not_recorded == ()


def test_the_committed_report_is_what_the_scorer_prints_for_the_committed_results():
    # read_text turns a CRLF checkout into LF, so a Windows clone compares equal too.
    committed = (RESULTS / "eval-report.md").read_text(encoding="utf-8")
    assert committed == format_report(evaluate(KEYS, RESPONSES))


def test_the_readme_quotes_the_reports_headline_numbers_and_limits_exactly():
    report = (RESULTS / "eval-report.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for quoted in ("300 rows, 1800 cells", "1798 of 1800", "99.9%", "99.6% to 100.0%", "2 of 300",
                   "1 of 300 rows (0.3%; 95% Wilson interval 0.1% to 1.9%)",
                   "Exact in 18 of 18 documents"):
        assert quoted in report, f"the report no longer says {quoted!r}"
        assert quoted in readme, f"the README does not say {quoted!r}"
    limits = report.split("## Limits of this evaluation\n", 1)[1].strip().splitlines()
    assert len(limits) == 3
    assert all(line in readme for line in limits)


@pytest.mark.parametrize("text", [
    '"api-subscription-key": "abc"', "sk_live_4f9a", '"headers": {"x": 1}',
    "Authorization: Bearer abc", '"token": "abc"', '"api_key": "abc"', '"apikey": "abc"'])
def test_the_credential_pattern_catches_a_key_a_header_and_a_token(text):
    assert CREDENTIAL.search(text)


@pytest.mark.parametrize("text", [
    "task_id", "desk_ref", '"confidence": 1', "IMPS/RZP291422089/RAZORPAY/SETTLEMENT",
    '"tokens_used"'])
def test_the_credential_pattern_leaves_ordinary_text_alone(text):
    assert CREDENTIAL.search(text) is None


def test_no_credential_is_committed_with_the_results():
    files = [p for p in RESULTS.rglob("*") if p.is_file()]
    assert len(files) == 37                              # 18 keys, 18 responses, the report
    for path in files:
        found = CREDENTIAL.search(path.read_text(encoding="utf-8"))
        assert found is None, f"{path.name} contains {found.group(0)!r}"
