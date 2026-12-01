"""
The record command: plan, confirm, send, save, stop. Offline, with a fake extractor.

Nothing here can reach Sarvam. An autouse fixture makes the client's only way to build
the real SDK client raise, and every test of the command replaces the extractor and the
key loader with stubs that fail the test if they are used when they should not be. A
past test in this project passed for the wrong reason and cost money when it failed
(NOTES.md, 2026-09-04), so a guard that stops a test spending is part of the tests.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

pytest.importorskip("fpdf")
pytest.importorskip("uharfbuzz")
pytest.importorskip("pypdfium2")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from fpdf import FPDF  # noqa: E402

from docai import client  # noqa: E402
from docai.client import MODE, ExtractionError, ExtractionResult, SarvamExtractor  # noqa: E402
from docai.corpus import build_documents  # noqa: E402
from docai.record import (  # noqa: E402
    PAGE_PAISE,
    PRICING_URL,
    RecordError,
    format_plan,
    format_stop,
    format_table,
    load_rows,
    plan_record,
    run_record,
)
from docai.render import LANGUAGES  # noqa: E402
from docai.schema import statement_schema_json  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "docai_cli.py"
OPENING = 25_000_000
SCHEMA = '{"schema": "sentinel"}'
FAKE_KEY = "not-a-real-key-0123456789"
HINDI = "वेतन जमा"
# What plan_record puts first to last for the one seed the fixture builds.
ORDER = [f"seed7_{code}_{condition}" for code in ("en", "hi", "bn")
         for condition in ("clean", "scanned")]
API_CODE = {"en": "en-IN", "hi": "hi-IN", "bn": "bn-IN"}


@pytest.fixture(autouse=True)
def no_real_api(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to build the real Sarvam client")
    monkeypatch.setattr(client, "_make_client", refuse)


def test_the_guard_against_the_real_api_works():
    with pytest.raises(AssertionError, match="real Sarvam client"):
        SarvamExtractor("any-key")


# --- fixtures and fakes -----------------------------------------------------

@pytest.fixture(scope="module")
def corpus_dir(tmp_path_factory, make_rows) -> Path:
    """Six real corpus documents (three languages, clean and scanned) of three rows."""
    folder = tmp_path_factory.mktemp("record-corpus")
    rows = make_rows(OPENING, [(100_000, None, 0), (200_000, None, 0), (None, 5_000, 0)])
    for code in LANGUAGES:
        for doc in build_documents(rows, OPENING, [], 7, code):
            (folder / f"{doc.name}.pdf").write_bytes(doc.pdf)
            (folder / f"{doc.name}.key.json").write_text(
                json.dumps(doc.key, ensure_ascii=False), encoding="utf-8")
    return folder


def raw_response(*, transactions: int | None = 3, pages: int = 1, usage: dict | None = None,
                 mode: dict | None = None, documents: list | None = None,
                 job_id: str = "job-1") -> dict:
    """The shape of the recorded probe response, with the fields record checks."""
    body: dict = {"opening_balance": "INR 2,50,000.00"}
    if transactions is not None:
        body["transactions"] = [{"serial": str(n), "narration": HINDI}
                                for n in range(1, transactions + 1)]
    return {
        "type": "extract", "job_id": job_id, "status": "completed",
        "usage": {"pages_total": pages, "pages_processed": pages, "pages_succeeded": pages,
                  "pages_failed": 0, "pages_discarded": 0} if usage is None else usage,
        "result": body, "annotations": {},
        "documents": [{"filename": "x.pdf", "page_count": pages, "status": "completed",
                       "partial": False, "failed_pages": [], "language": "en-IN"}]
        if documents is None else documents,
        "mode": {"requested": MODE, "ran": MODE} if mode is None else mode,
    }


class FakeExtractor:
    """Answers per file name: an exception is raised, a dict is the raw response."""

    def __init__(self, outcomes: dict[str, object] | None = None) -> None:
        self.outcomes = outcomes or {}
        self.calls: list[tuple[str, str, str]] = []

    def extract(self, pdf_path: Path, language: str, schema_json: str) -> ExtractionResult:
        self.calls.append((pdf_path.name, language, schema_json))
        outcome = self.outcomes.get(pdf_path.stem, raw_response())
        if isinstance(outcome, Exception):
            raise outcome
        assert isinstance(outcome, dict)
        return ExtractionResult.from_raw(outcome)


def names(items) -> list[str]:
    return [item.name for item in items]


# --- the plan ---------------------------------------------------------------

def test_the_plan_lists_every_document_with_its_language_pages_and_cost(corpus_dir, tmp_path):
    plan = plan_record(corpus_dir, tmp_path / "out")
    assert names(plan.items) == ORDER
    assert names(plan.pending) == ORDER and plan.recorded == ()
    assert [item.language for item in plan.items] == [
        API_CODE[name.split("_")[1]] for name in ORDER]
    assert {item.key_rows for item in plan.items} == {3}
    assert plan.pages == 6 and plan.cost_paise == 6 * PAGE_PAISE == 600


def test_pages_are_counted_from_the_pdf_not_taken_from_the_key(corpus_dir, tmp_path):
    folder = tmp_path / "corpus"
    folder.mkdir()
    shutil.copy(corpus_dir / "seed7_en_clean.key.json", folder)
    two_pages = FPDF()
    two_pages.add_page()
    two_pages.add_page()
    (folder / "seed7_en_clean.pdf").write_bytes(bytes(two_pages.output()))
    plan = plan_record(folder, tmp_path / "out")
    assert plan.pages == 2 and plan.cost_paise == 200


def test_a_document_with_a_saved_response_is_recorded_not_pending(corpus_dir, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "seed7_hi_clean.response.json").write_text("{}", encoding="utf-8")
    plan = plan_record(corpus_dir, out)
    assert names(plan.recorded) == ["seed7_hi_clean"]
    assert "seed7_hi_clean" not in names(plan.pending) and len(plan.pending) == 5
    assert plan.pages == 5 and plan.cost_paise == 500


def corrupt_key(mutate):
    def apply(folder: Path) -> None:
        path = folder / "seed7_en_clean.key.json"
        path.write_text(json.dumps(mutate(json.loads(path.read_text(encoding="utf-8")))),
                        encoding="utf-8")
    return apply


@pytest.mark.parametrize("damage, message", [
    (lambda f: (f / "seed7_en_clean.key.json").unlink(), "cannot read its key"),
    (lambda f: (f / "seed7_en_clean.key.json").write_text("{not json", encoding="utf-8"),
     "cannot read its key"),
    (corrupt_key(lambda k: {**k, "document": "seed7_other"}), "does not describe this document"),
    (corrupt_key(lambda k: {**k, "language": "fr"}), "unusable seed, language"),
    (corrupt_key(lambda k: {**k, "condition": "faded"}), "unusable seed, language"),
    (corrupt_key(lambda k: {**k, "rows": "three"}), "unusable seed, language"),
    (corrupt_key(lambda k: {**k, "seed": "7"}), "unusable seed, language"),
    (lambda f: (f / "seed7_en_clean.pdf").write_bytes(b"not a pdf"), "cannot read it as a PDF"),
], ids=["no-key", "bad-json", "wrong-document", "bad-language", "bad-condition",
        "rows-not-a-list", "seed-not-a-number", "not-a-pdf"])
def test_a_corpus_that_cannot_be_trusted_stops_the_plan(corpus_dir, tmp_path, damage, message):
    folder = tmp_path / "corpus"
    shutil.copytree(corpus_dir, folder)
    damage(folder)
    with pytest.raises(RecordError, match=message):
        plan_record(folder, tmp_path / "out")


def test_a_missing_or_empty_corpus_folder_is_reported(tmp_path):
    with pytest.raises(RecordError, match="no corpus folder"):
        plan_record(tmp_path / "nowhere", tmp_path / "out")
    (tmp_path / "empty").mkdir()
    with pytest.raises(RecordError, match="no PDFs"):
        plan_record(tmp_path / "empty", tmp_path / "out")


def test_planning_sends_nothing_and_writes_nothing(corpus_dir, tmp_path):
    out = tmp_path / "out"
    plan_record(corpus_dir, out)
    assert not out.exists()


def test_the_printed_plan_names_files_pages_cost_and_where_the_rate_comes_from(
        corpus_dir, tmp_path):
    out = tmp_path / "out"
    text = format_plan(plan_record(corpus_dir, out), out)
    for name in ORDER:
        assert f"{name}.pdf" in text
    assert "basic mode" in text and "Expected pages: 6" in text
    assert "Rs 6.00" in text and "Rs 1.00 per page" in text
    assert "excluding GST" in text and PRICING_URL in text
    assert "to send (6 files)" in text.lower()


def test_the_printed_plan_costs_only_what_would_be_sent(corpus_dir, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    for name in ORDER[:4]:
        (out / f"{name}.response.json").write_text("{}", encoding="utf-8")
    text = format_plan(plan_record(corpus_dir, out), out)
    assert "Expected pages: 2" in text and "Rs 2.00" in text
    assert "Already recorded, never sent again (4 files)" in text


def test_a_fully_recorded_corpus_prints_no_cost(corpus_dir, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    for name in ORDER:
        (out / f"{name}.response.json").write_text("{}", encoding="utf-8")
    plan = plan_record(corpus_dir, out)
    assert plan.pending == () and plan.cost_paise == 0
    assert "Expected" not in format_plan(plan, out)


# --- the run ----------------------------------------------------------------

def test_every_pending_file_is_sent_once_with_its_language_and_saved_as_received(
        corpus_dir, tmp_path):
    out = tmp_path / "out"
    plan = plan_record(corpus_dir, out)
    extractor = FakeExtractor()
    announced = []

    def note(item, number, total):
        announced.append((item.name, number, total))
    stop = run_record(plan.pending, extractor, SCHEMA, on_send=note)

    assert stop is None
    assert [(name, language) for name, language, _ in extractor.calls] == [
        (f"{n}.pdf", API_CODE[n.split("_")[1]]) for n in ORDER]
    assert {schema for *_, schema in extractor.calls} == {SCHEMA}
    assert announced == [(n, i, 6) for i, n in enumerate(ORDER, start=1)]
    for name in ORDER:
        text = (out / f"{name}.response.json").read_text(encoding="utf-8")
        assert text == json.dumps(raw_response(), indent=2, ensure_ascii=False)
        assert HINDI in text                          # readable, not \u-escaped
        assert json.loads(text) == raw_response()


def test_a_file_that_already_has_a_response_is_never_sent_again(corpus_dir, tmp_path):
    out = tmp_path / "out"
    plan = plan_record(corpus_dir, out)
    out.mkdir()
    recorded = out / "seed7_bn_clean.response.json"
    recorded.write_text('{"keep": "me"}', encoding="utf-8")
    extractor = FakeExtractor()

    # Even in the middle of a list, and before the earlier files are sent.
    with pytest.raises(RecordError, match="seed7_bn_clean already has a saved response"):
        run_record(plan.items, extractor, SCHEMA)

    assert extractor.calls == []
    assert recorded.read_text(encoding="utf-8") == '{"keep": "me"}'
    assert [p.name for p in out.iterdir()] == ["seed7_bn_clean.response.json"]


def test_a_response_that_appears_while_the_run_is_going_is_not_overwritten(
        corpus_dir, tmp_path):
    out = tmp_path / "out"
    plan = plan_record(corpus_dir, out)
    out.mkdir()
    second = out / f"{ORDER[1]}.response.json"

    class RacingExtractor(FakeExtractor):
        def extract(self, pdf_path, language, schema_json):
            if pdf_path.stem == ORDER[0]:
                second.write_text('{"someone": "else"}', encoding="utf-8")
            return super().extract(pdf_path, language, schema_json)

    extractor = RacingExtractor()
    with pytest.raises(RecordError, match="already has a saved response"):
        run_record(plan.pending, extractor, SCHEMA)
    assert [name for name, *_ in extractor.calls] == [f"{ORDER[0]}.pdf"]
    assert second.read_text(encoding="utf-8") == '{"someone": "else"}'


def test_the_first_failed_job_stops_the_run_and_nothing_is_retried(corpus_dir, tmp_path):
    out = tmp_path / "out"
    plan = plan_record(corpus_dir, out)
    failure = ExtractionError("job j-3 ended with status 'failed'", details={"status": "failed"})
    extractor = FakeExtractor({ORDER[2]: failure})

    stop = run_record(plan.pending, extractor, SCHEMA)

    assert [name for name, *_ in extractor.calls] == [f"{n}.pdf" for n in ORDER[:3]]
    assert stop is not None and stop.item.name == ORDER[2]
    assert "failed" in stop.reason and stop.details == {"status": "failed"}
    assert stop.saved is False and stop.unsent == 3
    assert sorted(p.name for p in out.iterdir()) == [f"{n}.response.json" for n in ORDER[:2]]


def test_a_failure_with_nothing_saved_says_it_may_still_have_been_billed(corpus_dir, tmp_path):
    out = tmp_path / "out"
    plan = plan_record(corpus_dir, out)
    stop = run_record(plan.pending, FakeExtractor({ORDER[0]: ExtractionError("timed out")}),
                      SCHEMA)
    text = format_stop(stop)
    assert f"Stopped at {ORDER[0]}.pdf" in text and "timed out" in text
    assert "No response was saved" in text and "may still have billed" in text
    assert "again and bill it again" in text
    assert "Nothing was retried. 5 later files not sent." in text


@pytest.mark.parametrize("response, fragment", [
    (raw_response(usage={"pages_total": 1, "pages_succeeded": 0, "pages_failed": 1,
                         "pages_discarded": 0}), "partial job"),
    (raw_response(usage={"pages_total": 1, "pages_succeeded": 1, "pages_failed": 0,
                         "pages_discarded": 1}), "partial job"),
    (raw_response(usage={"pages_total": 1, "pages_succeeded": 1, "pages_failed": 1,
                         "pages_discarded": 0}), "partial job"),
    (raw_response(documents=[{"filename": "x.pdf", "partial": True, "failed_pages": []}]),
     "marked partial"),
    (raw_response(documents=[{"filename": "x.pdf", "partial": False, "failed_pages": [1]}]),
     "marked partial"),
    (raw_response(mode={"requested": "basic", "ran": "advanced"}), "only basic mode"),
    (raw_response(mode={"requested": "advanced", "ran": "advanced"}), "only basic mode"),
    (raw_response(pages=2), "reports 2 pages for a file of 1"),
    ({k: v for k, v in raw_response().items() if k != "usage"}, "no usage block"),
], ids=["page-failed", "page-discarded", "page-failed-too", "document-partial",
        "document-failed-pages",
        "advanced-ran", "advanced-requested", "wrong-page-count", "no-usage"])
def test_a_job_that_is_complete_in_name_only_is_saved_then_stops_the_run(
        corpus_dir, tmp_path, response, fragment):
    out = tmp_path / "out"
    plan = plan_record(corpus_dir, out)
    extractor = FakeExtractor({ORDER[1]: response})

    stop = run_record(plan.pending, extractor, SCHEMA)

    assert fragment in stop.reason
    assert stop.item.name == ORDER[1] and stop.saved is True and stop.unsent == 4
    assert [name for name, *_ in extractor.calls] == [f"{n}.pdf" for n in ORDER[:2]]
    # Kept, because the job was billed and the evidence is what the money bought.
    assert json.loads((out / f"{ORDER[1]}.response.json").read_text(encoding="utf-8")) == response
    assert "counts as recorded" in format_stop(stop)


def test_a_billed_response_that_cannot_be_saved_is_reported_with_its_job_id(
        corpus_dir, tmp_path):
    out = tmp_path / "out"
    out.write_text("a file where the folder should be", encoding="utf-8")
    plan = plan_record(corpus_dir, out)
    with pytest.raises(RecordError, match=r"job 'job-9' came back but its response could not "):
        run_record(plan.pending, FakeExtractor({ORDER[0]: raw_response(job_id="job-9")}), SCHEMA)


def test_an_interrupted_write_never_leaves_something_that_counts_as_recorded(
        corpus_dir, tmp_path, monkeypatch):
    out = tmp_path / "out"
    plan = plan_record(corpus_dir, out)

    def die(self, target):
        raise OSError("disk full")
    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", die)
        with pytest.raises(RecordError, match="could not be saved"):
            run_record(plan.pending, FakeExtractor(), SCHEMA)

    assert plan_record(corpus_dir, out).recorded == ()


# --- the table --------------------------------------------------------------

def cells(line: str) -> list[str]:
    return re.split(r"\s{2,}", line.strip())


def test_the_table_has_counts_only(corpus_dir, tmp_path):
    out = tmp_path / "out"
    plan = plan_record(corpus_dir, out)
    extractor = FakeExtractor({
        "seed7_hi_clean": raw_response(transactions=2),       # short by one row
        "seed7_bn_clean": raw_response(transactions=None),    # no list at all
    })
    assert run_record(plan.pending, extractor, SCHEMA) is None

    table = format_table(load_rows(plan.items)).splitlines()

    assert cells(table[0]) == ["file", "language", "condition", "rows extracted", "rows in key",
                               "pages billed"]
    assert [cells(line) for line in table[1:]] == [
        ["seed7_en_clean", "en-IN", "clean", "3", "3", "1"],
        ["seed7_en_scanned", "en-IN", "scanned", "3", "3", "1"],
        ["seed7_hi_clean", "hi-IN", "clean", "2", "3", "1"],
        ["seed7_hi_scanned", "hi-IN", "scanned", "3", "3", "1"],
        ["seed7_bn_clean", "bn-IN", "clean", "no list", "3", "1"],
        ["seed7_bn_scanned", "bn-IN", "scanned", "3", "3", "1"],
    ]
    text = "\n".join(table).lower()
    for scoring_word in ("match", "accept", "flag", "quarantin", "chain", "%", "error"):
        assert scoring_word not in text


def test_pages_billed_is_what_the_response_reports_not_what_the_file_has(corpus_dir, tmp_path):
    out = tmp_path / "out"
    plan = plan_record(corpus_dir, out)
    stop = run_record(plan.pending, FakeExtractor({ORDER[0]: raw_response(pages=2)}), SCHEMA)
    assert stop is not None and stop.saved           # a 2-page bill for a 1-page file is kept
    [row] = load_rows(plan.items)
    assert row.item.pages == 1 and row.pages == 2
    assert cells(format_table([row]).splitlines()[1])[-1] == "2"


def test_the_table_lists_only_documents_that_have_a_saved_response(corpus_dir, tmp_path):
    out = tmp_path / "out"
    plan = plan_record(corpus_dir, out)
    run_record(plan.pending[:2], FakeExtractor(), SCHEMA)
    rows = load_rows(plan.items)
    assert [row.item.name for row in rows] == ORDER[:2]


def test_a_saved_response_that_cannot_be_read_is_reported_not_skipped(corpus_dir, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / f"{ORDER[0]}.response.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(RecordError, match="cannot read the saved response"):
        load_rows(plan_record(corpus_dir, out).items)
    (out / f"{ORDER[0]}.response.json").write_text('{"type": "digitise"}', encoding="utf-8")
    with pytest.raises(RecordError, match="cannot read the saved response"):
        load_rows(plan_record(corpus_dir, out).items)


# --- the command ------------------------------------------------------------

@pytest.fixture
def cli(monkeypatch):
    """The script, loaded in-process, with the real extractor and the key out of reach."""
    spec = importlib.util.spec_from_file_location("docai_cli_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def no_extractor(*args, **kwargs):
        raise AssertionError("an extractor was built when none should have been")

    def no_key(*args, **kwargs):
        raise AssertionError("the key was read when it should not have been")
    monkeypatch.setattr(module, "SarvamExtractor", no_extractor)
    monkeypatch.setattr(module, "load_api_key", no_key)
    return module


def run_command(cli, monkeypatch, capsys, corpus: Path, out: Path, answer):
    monkeypatch.setattr(sys, "argv", ["docai_cli.py", "record", "--corpus", str(corpus),
                                      "--out", str(out)])
    monkeypatch.setattr("builtins.input", answer)
    code = cli.main()
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def end_of_input(prompt: str = "") -> str:
    raise EOFError


@pytest.mark.parametrize("answer", [
    lambda prompt="": "no", lambda prompt="": "", lambda prompt="": "y",
    lambda prompt="": "yes please", lambda prompt="": "ye s", end_of_input,
], ids=["no", "empty", "y", "yes-please", "ye-s", "closed-stdin"])
def test_anything_but_yes_sends_nothing_and_never_reads_the_key(
        cli, monkeypatch, capsys, corpus_dir, tmp_path, answer):
    out = tmp_path / "out"
    code, stdout, _ = run_command(cli, monkeypatch, capsys, corpus_dir, out, answer)
    assert code == 1
    assert "Expected pages: 6" in stdout and "Rs 6.00" in stdout    # the plan came first
    assert "Nothing was sent." in stdout and "sending" not in stdout
    assert not out.exists()


def test_yes_records_every_file_then_prints_only_the_table(
        cli, monkeypatch, capsys, corpus_dir, tmp_path):
    out = tmp_path / "out"
    extractor = FakeExtractor()
    monkeypatch.setattr(cli, "load_api_key", lambda: FAKE_KEY)
    monkeypatch.setattr(cli, "SarvamExtractor", lambda key: extractor)

    code, stdout, stderr = run_command(cli, monkeypatch, capsys, corpus_dir, out,
                                       lambda prompt="": "yes")

    assert code == 0 and stderr == ""
    assert len(extractor.calls) == 6
    assert stdout.count("sending") == 6 and "[6/6] sending seed7_bn_scanned.pdf (bn-IN)" in stdout
    table = stdout[stdout.index("file  "):]
    assert len(table.strip().splitlines()) == 7
    assert FAKE_KEY not in stdout and FAKE_KEY not in stderr
    assert all(FAKE_KEY not in p.read_text(encoding="utf-8") for p in out.iterdir())


def test_the_command_hands_the_extractor_the_corpus_schema(
        cli, monkeypatch, capsys, corpus_dir, tmp_path):
    extractor = FakeExtractor()
    monkeypatch.setattr(cli, "load_api_key", lambda: FAKE_KEY)
    monkeypatch.setattr(cli, "SarvamExtractor", lambda key: extractor)
    run_command(cli, monkeypatch, capsys, corpus_dir, tmp_path / "out", lambda prompt="": "yes")
    assert {schema for *_, schema in extractor.calls} == {statement_schema_json()}


def test_a_stop_is_reported_on_stderr_with_the_table_so_far_and_exit_code_2(
        cli, monkeypatch, capsys, corpus_dir, tmp_path):
    out = tmp_path / "out"
    extractor = FakeExtractor({ORDER[1]: ExtractionError("job j-2 ended with status 'failed'")})
    monkeypatch.setattr(cli, "load_api_key", lambda: FAKE_KEY)
    monkeypatch.setattr(cli, "SarvamExtractor", lambda key: extractor)

    code, stdout, stderr = run_command(cli, monkeypatch, capsys, corpus_dir, out,
                                       lambda prompt="": "yes")

    assert code == 2
    assert len(extractor.calls) == 2
    assert f"Stopped at {ORDER[1]}.pdf" in stderr and "Nothing was retried" in stderr
    assert "4 later files not sent" in stderr
    assert len(stdout[stdout.index("file  "):].strip().splitlines()) == 2    # header + 1 row


def test_a_second_run_sends_only_what_is_missing(
        cli, monkeypatch, capsys, corpus_dir, tmp_path):
    out = tmp_path / "out"
    monkeypatch.setattr(cli, "load_api_key", lambda: FAKE_KEY)
    first = FakeExtractor({ORDER[2]: ExtractionError("job j-3 ended with status 'failed'")})
    monkeypatch.setattr(cli, "SarvamExtractor", lambda key: first)
    run_command(cli, monkeypatch, capsys, corpus_dir, out, lambda prompt="": "yes")

    second = FakeExtractor()
    monkeypatch.setattr(cli, "SarvamExtractor", lambda key: second)
    code, stdout, _ = run_command(cli, monkeypatch, capsys, corpus_dir, out,
                                  lambda prompt="": "yes")

    assert code == 0
    assert [name for name, *_ in second.calls] == [f"{n}.pdf" for n in ORDER[2:]]
    assert "Already recorded, never sent again (2 files)" in stdout
    assert "Expected pages: 4" in stdout


def test_a_fully_recorded_corpus_neither_asks_nor_sends(
        cli, monkeypatch, capsys, corpus_dir, tmp_path):
    out = tmp_path / "out"
    plan = plan_record(corpus_dir, out)
    run_record(plan.pending, FakeExtractor(), SCHEMA)

    def must_not_ask(prompt: str = "") -> str:
        raise AssertionError("asked for a yes with nothing to send")
    code, stdout, _ = run_command(cli, monkeypatch, capsys, corpus_dir, out, must_not_ask)

    assert code == 0 and "Nothing to send" in stdout
    assert len(stdout[stdout.index("file  "):].strip().splitlines()) == 7


def test_a_missing_key_after_yes_is_a_clean_error_and_sends_nothing(
        cli, monkeypatch, capsys, corpus_dir, tmp_path):
    def no_key():
        raise ExtractionError("SARVAM_API_KEY is not set")
    monkeypatch.setattr(cli, "load_api_key", no_key)
    out = tmp_path / "out"
    code, _, stderr = run_command(cli, monkeypatch, capsys, corpus_dir, out,
                                  lambda prompt="": "yes")
    assert code == 2 and "SARVAM_API_KEY is not set" in stderr and "Traceback" not in stderr
    assert not out.exists()


def test_a_broken_corpus_is_a_clean_error(cli, monkeypatch, capsys, tmp_path):
    code, _, stderr = run_command(cli, monkeypatch, capsys, tmp_path / "nowhere",
                                  tmp_path / "out", lambda prompt="": "yes")
    assert code == 2 and "no corpus folder" in stderr and "Traceback" not in stderr
