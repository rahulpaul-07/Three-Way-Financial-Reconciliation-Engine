"""
Command line for the document front end (src/docai).

    python scripts/docai_cli.py probe           # render one statement; replay the saved response
    python scripts/docai_cli.py probe --live    # make ONE paid Sarvam call (about Rs 1) and save it
    python scripts/docai_cli.py validate [FILE] # validate a saved response; no network
    python scripts/docai_cli.py corpus          # build the 18-PDF test corpus; no network
    python scripts/docai_cli.py record          # PAID: send the corpus, after you type yes
    python scripts/docai_cli.py eval            # score the recorded responses; no network

The probe is the first milestone: one English statement rendered from
data/bank.csv, one Extract call in basic mode, the result printed as rows and
the shape of the JSON printed as it came back.

validate runs the statement validator on a saved Extract response (default: the
recorded probe in tests_docai/fixtures) and prints what it accepted, flagged and
quarantined, with the reason for every row that is not clean. It never calls the
API and never reads the key.

corpus runs the generator for each seed and writes, for every seed, language and
condition, one image-only statement PDF and its answer key (default folder:
.docai/corpus, which is gitignored). The same seeds always give the same files.
It never calls the API.

record sends each corpus PDF to Sarvam Extract (basic mode, language passed
explicitly) and saves every response as received in .docai/responses, one file per
document. It first prints the files, the expected pages and the expected cost, and
sends nothing until you type yes. A document that already has a saved response is
never sent again. The first failed or partial job stops the run and nothing is
retried, because every submission is billed. It then prints a table of counts only;
nothing is scored.

eval scores the recorded responses against the answer keys, offline: field accuracy
per language and condition with Wilson intervals, every mismatched cell, whether the
validator found each statement's gap, the rows with a wrong cell that it accepted
unflagged (the silent errors), and Sarvam's confidence on right and wrong cells. It
prints the report and saves the same markdown to .docai/eval-report.md. Without
recorded responses in .docai (a fresh clone) it scores the results committed in
results/docai instead and rewrites results/docai/eval-report.md, which comes out
unchanged unless the scoring code changed.

Without --live nothing is sent anywhere. With --live, the call is refused if a
saved response already exists, so a second run cannot silently spend again or
overwrite a recorded result; delete the file to record a new one. The statement
is synthetic: Sarvam keeps uploads for 45 days, so only synthetic documents go.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, NamedTuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from docai.client import (  # noqa: E402
    ExtractionError,
    ExtractionResult,
    SarvamExtractor,
    load_api_key,
)
from docai.corpus import SEEDS, CorpusError, build_corpus  # noqa: E402
from docai.evaluate import EvalError, evaluate  # noqa: E402
from docai.evaluate_report import format_report  # noqa: E402
from docai.record import (  # noqa: E402
    Item,
    RecordError,
    format_plan,
    format_stop,
    format_table,
    load_rows,
    plan_record,
    run_record,
)
from docai.render import render_statement  # noqa: E402
from docai.schema import ROW_FIELDS, statement_schema_json  # noqa: E402
from docai.validate import (  # noqa: E402
    StatementShapeError,
    ValidationResult,
    validate_statement,
)
from generate_data import Generator  # noqa: E402
from matcher import load  # noqa: E402

PROBE_LANGUAGE = "en-IN"
LOCAL_DIR = ROOT / ".docai"                     # a local run: gitignored, never committed
COMMITTED_DIR = ROOT / "results" / "docai"      # the recorded run, committed with its report
DEFAULT_RESPONSE = ROOT / "tests_docai" / "fixtures" / "statement_en.response.json"
_COLUMN_WIDTHS = {"serial": 3, "date": 10, "narration": 52, "ref_no": 13,
                  "debit": 12, "credit": 12, "balance": 13}


def shape(value: Any) -> str:
    """A compact type-level picture of a JSON value; a list shows its first item."""
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k}: {shape(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return f"list[{len(value)}] of {shape(value[0])}" if value else "list[0]"
    return "null" if value is None else type(value).__name__


def _cell(value: Any) -> str:
    return "<null>" if value is None else str(value)


def print_rows(transactions: list[Any]) -> None:
    print("  ".join(f.ljust(_COLUMN_WIDTHS[f]) for f in ROW_FIELDS))
    for item in transactions:
        row = item if isinstance(item, dict) else {}
        print("  ".join(_cell(row.get(f)).ljust(_COLUMN_WIDTHS[f]) for f in ROW_FIELDS))


def report(extraction: ExtractionResult, expected_rows: int) -> int:
    result = extraction.result
    print(f"\nJob {extraction.job_id}, pages billed: {extraction.pages}")
    print(f"Opening balance: {_cell(result.get('opening_balance'))}   "
          f"Closing balance: {_cell(result.get('closing_balance'))}\n")

    transactions = result.get("transactions")
    if not isinstance(transactions, list):
        print(f"No transactions list in the result; result is {shape(result)}")
        return 1
    print_rows(transactions)

    match = len(transactions) == expected_rows
    print(f"\nRow count: {len(transactions)} extracted vs {expected_rows} in bank.csv"
          f" -> {'MATCH' if match else 'MISMATCH'}")

    print("\nShape of the JSON result:")
    print(f"  top-level keys: {', '.join(extraction.raw)}")
    print(f"  usage:       {json.dumps(extraction.raw.get('usage'))}")
    print(f"  result:      {shape(result)}")
    print(f"  annotations: {shape(extraction.annotations)}")
    annotated = extraction.annotations.get("transactions")
    first = annotated[0] if isinstance(annotated, list) and annotated else annotated
    print("  annotations['transactions'][0]:")
    print("    " + json.dumps(first, indent=2, ensure_ascii=False).replace("\n", "\n    "))
    return 0 if match else 1


def cmd_probe(args: argparse.Namespace) -> int:
    bank = load(args.data)[3]
    args.out.mkdir(parents=True, exist_ok=True)
    pdf = args.out / "statement_en.pdf"
    saved = args.out / "statement_en.response.json"

    render_statement(bank, pdf, opening_paise=Generator.opening_balance_paise)
    print(f"Rendered {len(bank)} bank rows from {args.data / 'bank.csv'} to {pdf}")

    if args.live:
        if saved.exists():
            print(f"{saved} already exists; refusing to spend again. "
                  "Delete it to record a new response.", file=sys.stderr)
            return 2
        extractor = SarvamExtractor(load_api_key())
        print(f"Calling Sarvam Document AI Extract ({PROBE_LANGUAGE}, basic mode) ...")
        extraction = extractor.extract(pdf, PROBE_LANGUAGE, statement_schema_json())
        saved.write_text(json.dumps(extraction.raw, indent=2, ensure_ascii=False),
                         encoding="utf-8")
        print(f"Saved the response to {saved}")
    elif saved.exists():
        extraction = ExtractionResult.from_raw(json.loads(saved.read_text(encoding="utf-8")))
        print(f"Replaying the saved response {saved} (no API call)")
    else:
        print("No saved response yet. Run with --live to make one paid call.")
        return 0
    return report(extraction, expected_rows=len(bank))


def print_validation(out: ValidationResult) -> None:
    print(f"extracted   {out.extracted}")
    print(f"accepted    {len(out.accepted)}  "
          f"(clean {len(out.accepted) - len(out.flagged)}, flagged {len(out.flagged)})")
    print(f"quarantined {len(out.quarantined)}")
    print(f"statement problems: {len(out.problems)}")
    balanced = len(out.accepted) + len(out.quarantined) == out.extracted
    print(f"accepted + quarantined == extracted: {'yes' if balanced else 'NO'}")

    lines: list[str] = []
    for row in out.flagged:
        for flag in row.flags:
            gap = "" if flag.gap_paise is None else f" gap_paise={flag.gap_paise}"
            lines.append(f"FLAGGED     row {row.index} ({row.row.bank_txn_id}, "
                         f"serial {row.serial}) {flag.code.value}{gap}\n            {flag.message}")
    for held in out.quarantined:
        for reason in held.reasons:
            lines.append(f"QUARANTINED row {held.index} (serial {held.serial}) "
                         f"{reason.code.value}: {reason.message}")
    for problem in out.problems:
        lines.append(f"PROBLEM     {problem.code.value}: {problem.message}")
    if lines:
        print()
        print("\n".join(lines))


def cmd_validate(args: argparse.Namespace) -> int:
    # Reasons can echo a hostile cell; on a console that cannot show it, escape
    # it rather than crash while reporting.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        raw = json.loads(args.response.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:   # ValueError covers bad JSON and bad UTF-8
        print(f"error: cannot read {args.response.name} ({type(exc).__name__})", file=sys.stderr)
        return 2
    if not isinstance(raw, dict):
        print(f"error: {args.response.name} is not an Extract response", file=sys.stderr)
        return 2
    extraction = ExtractionResult.from_raw(raw)
    try:
        out = validate_statement(extraction.result)
    except StatementShapeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(f"Validating {args.response} (no API call)\n")
    print_validation(out)
    return 0


def cmd_corpus(args: argparse.Namespace) -> int:
    try:
        documents = build_corpus(args.out, tuple(args.seeds))
    except OSError as exc:
        print(f"error: cannot write the corpus to {args.out} ({type(exc).__name__})",
              file=sys.stderr)
        return 2
    print(f"Built {len(documents)} documents and their keys in {args.out}\n")
    for doc in documents:
        key = doc.key
        gaps = ", ".join(str(g["serial"]) for g in key["gap_rows"]) or "none"
        line = f"{doc.name + '.pdf':<26} {len(key['rows']):>3} rows, gap before serial {gaps}"
        d = key["degradation"]
        if d:
            line += (f"\n{'':<26} rotation {d['rotation_deg']:+.2f} deg, "
                     f"light drift {d['drift_strength']:.2f} dim at {d['drift_edge']}, "
                     f"blur {d['blur_radius']:.2f} px, noise {d['noise_amplitude']} levels, "
                     f"JPEG q{d['jpeg_quality']}")
        print(line)
    return 0


def _confirmed() -> bool:
    """True only for a typed 'yes'. A closed stdin or anything else cancels."""
    try:
        answer = input("\nType yes to send these files to Sarvam (this is billed): ")
    except EOFError:
        print()     # the prompt line was left open
        return False
    return answer.strip().lower() == "yes"


def _announce(item: Item, number: int, total: int) -> None:
    print(f"[{number}/{total}] sending {item.pdf.name} ({item.language}) ...", flush=True)


def cmd_record(args: argparse.Namespace) -> int:
    # A stop reason can echo server text; escape what the console cannot show.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    plan = plan_record(args.corpus, args.out)
    print(format_plan(plan, args.out))
    stop = None
    if not plan.pending:
        print("\nNothing to send: every document already has a saved response.")
    elif not _confirmed():
        print("Nothing was sent.")
        return 1
    else:
        # The key is read only now, after the yes, and is never printed or saved.
        extractor = SarvamExtractor(load_api_key())
        print()
        stop = run_record(plan.pending, extractor, statement_schema_json(), on_send=_announce)
    print()
    print(format_table(load_rows(plan.items)))
    if stop:
        print(f"\n{format_stop(stop)}", file=sys.stderr)
        return 2
    return 0


class EvalPaths(NamedTuple):
    corpus: Path
    responses: Path
    report: Path
    committed: bool     # the inputs are the committed results, not a local run


def eval_paths(args: argparse.Namespace, local: Path, committed: Path) -> EvalPaths:
    """Where eval reads and writes. A flag always wins. Otherwise a local run is scored, and
    when .docai holds no recorded responses (a fresh clone) the committed results are.

    The test is on .docai/responses, not on .docai, because probe and corpus create .docai
    too: after either, a clone has the folder but nothing to score.
    """
    use_committed = not (local / "responses").is_dir()
    base = committed if use_committed else local
    keys = "keys" if use_committed else "corpus"
    return EvalPaths(
        corpus=args.corpus or base / keys,
        responses=args.responses or base / "responses",
        report=args.report or base / "eval-report.md",
        committed=use_committed and (args.corpus is None or args.responses is None),
    )


def cmd_eval(args: argparse.Namespace) -> int:
    # The report quotes extracted text; escape what the console cannot show.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="backslashreplace")
    paths = eval_paths(args, LOCAL_DIR, COMMITTED_DIR)
    if paths.committed:
        print("No recorded responses in .docai: scoring the committed results in results/docai.\n")
    report = format_report(evaluate(paths.corpus, paths.responses))
    print(report)
    try:
        paths.report.parent.mkdir(parents=True, exist_ok=True)
        # LF on every platform, so the report is the same bytes wherever it is regenerated.
        paths.report.write_text(report, encoding="utf-8", newline="\n")
    except OSError as exc:
        print(f"error: cannot save the report to {paths.report} ({type(exc).__name__})",
              file=sys.stderr)
        return 2
    print(f"Saved the report to {paths.report}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    probe = sub.add_parser("probe", help="render one statement and extract it once")
    probe.add_argument("--data", type=Path, default=ROOT / "data",
                       help="folder holding bank.csv (default: data)")
    probe.add_argument("--out", type=Path, default=ROOT / ".docai" / "probe",
                       help="where the PDF and the response go (default: .docai/probe)")
    probe.add_argument("--live", action="store_true", help="make one paid Sarvam call")
    probe.set_defaults(func=cmd_probe)

    validate = sub.add_parser("validate", help="validate a saved Extract response, offline")
    validate.add_argument("response", nargs="?", type=Path, default=DEFAULT_RESPONSE,
                          help="a saved response JSON (default: the recorded probe fixture)")
    validate.set_defaults(func=cmd_validate)

    corpus = sub.add_parser("corpus", help="build the image-only test corpus, offline")
    corpus.add_argument("--out", type=Path, default=ROOT / ".docai" / "corpus",
                        help="where the PDFs, keys and generator batches go "
                             "(default: .docai/corpus)")
    corpus.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS),
                        help=f"generator seeds (default: {' '.join(map(str, SEEDS))})")
    corpus.set_defaults(func=cmd_corpus)

    record = sub.add_parser("record", help="PAID: record Sarvam responses for the corpus")
    record.add_argument("--corpus", type=Path, default=ROOT / ".docai" / "corpus",
                        help="the folder the corpus command built (default: .docai/corpus)")
    record.add_argument("--out", type=Path, default=ROOT / ".docai" / "responses",
                        help="where the responses go (default: .docai/responses)")
    record.set_defaults(func=cmd_record)

    score = sub.add_parser("eval", help="score the recorded responses against the keys, offline")
    # The defaults depend on what is on disk, so they are worked out in eval_paths.
    score.add_argument("--corpus", type=Path, default=None,
                       help="the folder holding the answer keys (default: .docai/corpus; "
                            "results/docai/keys when .docai has no recorded responses)")
    score.add_argument("--responses", type=Path, default=None,
                       help="the recorded responses (default: .docai/responses; "
                            "results/docai/responses when .docai has none)")
    score.add_argument("--report", type=Path, default=None,
                       help="where the markdown report is saved, replacing any earlier one "
                            "(default: .docai/eval-report.md; results/docai/eval-report.md "
                            "when .docai has no recorded responses)")
    score.set_defaults(func=cmd_eval)

    args = ap.parse_args()
    try:
        return args.func(args)
    except (CorpusError, RecordError, EvalError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except ExtractionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if exc.details:
            print(json.dumps(exc.details, indent=2, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
