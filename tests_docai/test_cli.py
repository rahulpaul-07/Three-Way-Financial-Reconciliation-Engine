"""
The `validate` and `corpus` subcommands of scripts/docai_cli.py, run as real child
processes so the argument parsing, the defaults and the output are all exercised.
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("fpdf")   # the script imports the renderer at start-up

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
