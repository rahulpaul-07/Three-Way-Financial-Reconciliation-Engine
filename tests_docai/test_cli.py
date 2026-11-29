"""
The `validate` and `corpus` subcommands of scripts/docai_cli.py, run as real child
processes so the argument parsing, the defaults and the output are all exercised. Where
eval looks by default depends on what is on disk, so that choice is also tested in
process, against temporary folders.
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("fpdf")   # the script imports the renderer at start-up

from evalcase import damaged, make_key, write_document  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "docai_cli.py"
FIXTURE = ROOT / "tests_docai" / "fixtures" / "statement_en.response.json"


def run_cli(command: str, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "SARVAM_API_KEY"}
    # An ASCII console: the reasons must be escaped, not crash the report.
    env["PYTHONIOENCODING"] = "ascii"
    return subprocess.run([sys.executable, str(SCRIPT), command, *args], env=env,
                          capture_output=True, text=True, encoding="ascii", timeout=120,
                          check=False)


def run_validate(*args: str) -> subprocess.CompletedProcess[str]:
    return run_cli("validate", *args)


def test_validate_summarises_the_default_and_a_given_response_offline(tmp_path):
    # The recorded probe, with no API key in the environment: one flagged row.
    default = run_validate()
    assert default.returncode == 0, default.stderr
    for line in ("extracted   17",
                 "accepted    17  (clean 16, flagged 1)",
                 "quarantined 0",
                 "statement problems: 0",
                 "accepted + quarantined == extracted: yes",
                 "FLAGGED     row 13 (STM000013, serial 13) CHAIN_BREAK gap_paise=722729"):
        assert line in default.stdout

    # A damaged copy passed by path: a misread balance and a native-digit amount.
    damaged = json.loads(FIXTURE.read_text(encoding="utf-8"))
    transactions = copy.deepcopy(damaged["result"]["transactions"])
    transactions[4]["credit"] = "१२३.00"
    transactions[7]["balance"] = "3,02,665.51"
    damaged["result"]["transactions"] = transactions
    path = tmp_path / "damaged.response.json"
    path.write_text(json.dumps(damaged, ensure_ascii=False), encoding="utf-8")

    out = run_validate(str(path))
    assert out.returncode == 0, out.stderr
    for line in ("extracted   17",
                 "accepted    15  (clean 14, flagged 1)",
                 "quarantined 2",
                 "accepted + quarantined == extracted: yes",
                 "QUARANTINED row 5 (serial 5) UNPARSEABLE_AMOUNT",
                 "QUARANTINED row 8 (serial 8) MISREAD_BALANCE"):
        assert line in out.stdout
    assert "\\u0967" in out.stdout      # the hostile cell is shown escaped


def test_corpus_builds_a_seed_offline_and_lists_every_file(tmp_path):
    out = run_cli("corpus", "--out", str(tmp_path), "--seeds", "7")
    assert out.returncode == 0, out.stderr
    assert "Built 6 documents and their keys" in out.stdout
    for language in ("en", "hi", "bn"):
        assert f"seed7_{language}_clean.pdf" in out.stdout
        assert f"seed7_{language}_scanned.pdf" in out.stdout
        assert (tmp_path / f"seed7_{language}_scanned.pdf").stat().st_size > 0
        assert (tmp_path / f"seed7_{language}_clean.key.json").is_file()
    assert "15 rows, gap before serial 1" in out.stdout
    assert "JPEG q" in out.stdout and "blur" in out.stdout   # the damage is reported


def test_corpus_reports_an_unwritable_folder_without_a_traceback(tmp_path):
    blocked = tmp_path / "not-a-folder"
    blocked.write_text("x", encoding="utf-8")        # a file where the folder should be
    out = run_cli("corpus", "--out", str(blocked), "--seeds", "7")
    assert out.returncode == 2
    assert "error: cannot write the corpus to" in out.stderr
    assert "Traceback" not in out.stderr


def make_run(tmp_path: Path, **row_changes: dict) -> tuple[Path, Path, Path]:
    """A one-document corpus and its recorded response, in a temporary folder."""
    corpus, responses = tmp_path / "corpus", tmp_path / "responses"
    key = make_key("seed1_hi_scanned", language="hi", condition="scanned")
    write_document(corpus, responses, key, damaged(key, **row_changes))
    return corpus, responses, tmp_path / "out" / "eval-report.md"


def run_eval(corpus: Path, responses: Path, report: Path) -> subprocess.CompletedProcess[str]:
    return run_cli("eval", "--corpus", str(corpus), "--responses", str(responses),
                   "--report", str(report))


def test_eval_scores_a_recorded_run_offline_and_saves_the_same_report(tmp_path):
    # A Hindi narration that is wrong but well formed: the validator cannot see it.
    corpus, responses, report = make_run(
        tmp_path, r2={"narration": "UPI/\u0905\u0917\u0938\u094d\u0924"})
    out = run_eval(corpus, responses, report)
    assert out.returncode == 0, out.stderr
    assert "**Silent errors: 1 of 4 rows (25.0%" in out.stdout
    assert "Cells matching the key: 23 of 24." in out.stdout
    assert "\\u0905" in out.stdout                      # the ASCII console got it escaped
    assert f"Saved the report to {report}" in out.stdout
    saved = report.read_text(encoding="utf-8")          # the file keeps the Hindi letters
    assert "UPI/\u0905\u0917\u0938\u094d\u0924" in saved
    assert saved.startswith("# Extraction scored against the answer keys")
    # The console shows the saved report, with what an ASCII console cannot print escaped.
    assert saved.rstrip("\n").encode("ascii", "backslashreplace").decode("ascii") in out.stdout
    assert b"\r" not in report.read_bytes()             # LF, so every platform writes the same file


def test_eval_without_a_corpus_or_responses_is_a_clean_error(tmp_path):
    missing = tmp_path / "nothing"
    out = run_eval(missing, missing, tmp_path / "report.md")
    assert out.returncode == 2
    assert "error: no answer keys in" in out.stderr
    assert "Traceback" not in out.stderr
    assert not (tmp_path / "report.md").exists()

    corpus, _, report = make_run(tmp_path)
    out = run_eval(corpus, tmp_path / "no-responses", report)
    assert out.returncode == 2 and "error: no recorded responses in" in out.stderr
    assert not report.exists()


def test_eval_reports_an_unwritable_report_path_without_a_traceback(tmp_path):
    corpus, responses, _ = make_run(tmp_path)
    blocked = tmp_path / "not-a-folder"
    blocked.write_text("x", encoding="utf-8")           # a file where the folder should be
    out = run_eval(corpus, responses, blocked / "report.md")
    assert out.returncode == 2
    assert "error: cannot save the report to" in out.stderr
    assert "Traceback" not in out.stderr
    assert "# Extraction scored against the answer keys" in out.stdout   # still shown


@pytest.fixture(scope="module")
def cli():
    spec = importlib.util.spec_from_file_location("docai_cli_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def eval_args(**flags: Path) -> argparse.Namespace:
    return argparse.Namespace(**{"corpus": None, "responses": None, "report": None, **flags})


def test_eval_defaults_to_the_local_run_when_it_has_recorded_responses(cli, tmp_path):
    local, committed = tmp_path / "docai", tmp_path / "results"
    (local / "responses").mkdir(parents=True)
    assert cli.eval_paths(eval_args(), local, committed) == cli.EvalPaths(
        local / "corpus", local / "responses", local / "eval-report.md", committed=False)


def test_eval_defaults_to_the_committed_results_when_there_is_nothing_to_score_locally(
        cli, tmp_path):
    local, committed = tmp_path / "docai", tmp_path / "results"
    expected = cli.EvalPaths(committed / "keys", committed / "responses",
                             committed / "eval-report.md", committed=True)
    assert cli.eval_paths(eval_args(), local, committed) == expected    # no .docai at all
    # probe and corpus create .docai too; a clone that ran either still has nothing to score.
    (local / "probe").mkdir(parents=True)
    (local / "corpus").mkdir()
    assert cli.eval_paths(eval_args(), local, committed) == expected


def test_a_flag_wins_over_either_default(cli, tmp_path):
    local, committed = tmp_path / "docai", tmp_path / "results"
    mine, report = tmp_path / "mine", tmp_path / "mine" / "report.md"
    one = cli.eval_paths(eval_args(corpus=mine), local, committed)
    assert (one.corpus, one.responses, one.committed) == (mine, committed / "responses", True)
    every = cli.eval_paths(eval_args(corpus=mine, responses=mine, report=report), local, committed)
    assert every == cli.EvalPaths(mine, mine, report, committed=False)  # nothing committed is read
    (local / "responses").mkdir(parents=True)
    got = cli.eval_paths(eval_args(report=report), local, committed)
    assert got == cli.EvalPaths(local / "corpus", local / "responses", report, committed=False)


def test_eval_without_a_local_run_scores_and_rewrites_the_committed_results(
        cli, tmp_path, monkeypatch, capsys):
    committed = tmp_path / "results"
    key = make_key("seed1_en_clean")
    write_document(committed / "keys", committed / "responses", key, damaged(key))
    monkeypatch.setattr(cli, "LOCAL_DIR", tmp_path / "no-local-run")
    monkeypatch.setattr(cli, "COMMITTED_DIR", committed)

    assert cli.cmd_eval(eval_args()) == 0
    shown = capsys.readouterr().out
    assert "scoring the committed results in results/docai." in shown
    assert "Cells matching the key: 24 of 24." in shown
    saved = (committed / "eval-report.md").read_bytes()
    assert saved.startswith(b"# Extraction scored against the answer keys")
    assert b"\r" not in saved
    assert not (tmp_path / "no-local-run").exists()     # the fallback never creates .docai
