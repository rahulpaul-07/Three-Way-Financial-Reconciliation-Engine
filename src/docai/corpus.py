"""
Build the test corpus: 3 seeds x 3 languages x 2 conditions = 18 one-page,
image-only statement PDFs, each with an answer key.

The rows come from the existing generator (src/generate_data.py, run unmodified
once per seed), so the statements carry the generator's real defect: one
settlement's statement line is dropped while the running balance keeps moving.
The key records that gap, and `locate_gaps` refuses to build a document unless
three independent sources agree on it: the balance chain, the generator's
ground truth, and the settlement's own total.

The only variables across the 18 files are language (en, hi, bn) and condition
(clean, or scanned with seeded damage). Every file is an image, so a reader is
tested on reading the page and not on a text layer; see NOTES.md for why a text
layer is not an option for Hindi and Bengali.
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from docai.degrade import (
    RASTER_DPI,
    Degradation,
    degrade,
    draw_degradation,
    image_only_pdf,
    jpeg_bytes,
    rasterise,
)
from docai.render import LANGUAGES, LOCALES, format_inr, printed_row, statement_pdf
from generate_data import Generator
from matcher import BankRow, load

SEEDS = (42, 7, 2026)
CONDITIONS = ("clean", "scanned")

_GENERATOR = Path(__file__).resolve().parents[1] / "generate_data.py"
_GAP_PREFIX = "GAP_BEFORE_"
_GAP_ENTITY = "statement_gap"


class CorpusError(Exception):
    """The corpus cannot be built honestly; the message says why."""


@dataclass(frozen=True)
class Gap:
    """A statement line the bank printed no row for, found where the balance jumps."""

    serial: int            # printed serial of the first row after the missing line
    bank_txn_id: str       # that row's id; also the id in the generator's ground truth
    gap_paise: int
    settlement_id: str     # the settlement whose payout line is missing
    ground_truth_id: str


@dataclass(frozen=True)
class Document:
    name: str              # file stem, e.g. seed7_hi_scanned
    pdf: bytes
    key: dict[str, Any]


def generate_batch(seed: int, data_dir: Path) -> None:
    """Run the unmodified generator for `seed` into `data_dir`."""
    done = subprocess.run(
        [sys.executable, str(_GENERATOR), "--seed", str(seed), "--out", str(data_dir)],
        capture_output=True, text=True, check=False,
    )
    if done.returncode != 0:
        raise CorpusError(f"generate_data.py --seed {seed} failed: {done.stderr.strip()[-400:]}")


def _read_gap_truth(data_dir: Path) -> dict[str, tuple[str, str]]:
    """{bank_txn_id of the row after the gap: (ground_truth_id, settlement_id)}."""
    truth: dict[str, tuple[str, str]] = {}
    with (data_dir / "ground_truth.csv").open(encoding="utf-8-sig", newline="") as f:
        for record in csv.DictReader(f):
            if record["entity_type"] != _GAP_ENTITY:
                continue
            entity_id = record["entity_id"]
            if not entity_id.startswith(_GAP_PREFIX):
                raise CorpusError(f"unexpected ground-truth gap id {entity_id!r}")
            truth[entity_id[len(_GAP_PREFIX):]] = (entity_id, record["expected_match_target"])
    return truth


def locate_gaps(rows: list[BankRow], opening_paise: int,
                truth: dict[str, tuple[str, str]], settlement_totals: dict[str, int]) -> list[Gap]:
    """Find every balance jump and prove it is the gap the generator planted.

    Walks the chain from the account's true opening balance, so a missing line
    before the first row is found too. Raises CorpusError unless the jumps, the
    ground truth and the settlement totals describe exactly the same gaps.
    """
    found: dict[str, Gap] = {}
    expected = opening_paise
    for serial, row in enumerate(rows, start=1):
        jump = row.balance_paise - (expected + row.movement_paise)
        if jump != 0:
            known = truth.get(row.bank_txn_id)
            found[row.bank_txn_id] = Gap(serial, row.bank_txn_id, jump,
                                         known[1] if known else "", known[0] if known else "")
        expected = row.balance_paise

    if set(found) != set(truth):
        raise CorpusError(f"balance jumps before {sorted(found)} but the ground truth "
                          f"records gaps before {sorted(truth)}")
    for gap in found.values():
        total = settlement_totals.get(gap.settlement_id)
        if total != gap.gap_paise:
            raise CorpusError(f"gap before {gap.bank_txn_id} is {gap.gap_paise} paise but "
                              f"settlement {gap.settlement_id!r} totals {total}")
    return sorted(found.values(), key=lambda g: g.serial)


def _key(name: str, seed: int, language: str, condition: str, rows: list[BankRow],
         opening_paise: int, gaps: list[Gap], degradation: Degradation | None) -> dict[str, Any]:
    loc = LOCALES[language]
    entries = []
    for serial, row in enumerate(rows, start=1):
        _, date, narration, ref_no, debit, credit, balance = printed_row(serial, row, loc)
        entries.append({
            "serial": serial, "bank_txn_id": row.bank_txn_id,
            "date": date, "date_iso": row.value_date.isoformat(),
            "narration": narration, "ref_no": ref_no or None,
            "debit": debit or None, "credit": credit or None, "balance": balance,
            "debit_paise": row.debit_paise, "credit_paise": row.credit_paise,
            "balance_paise": row.balance_paise,
        })
    return {
        "document": name, "seed": seed, "language": language, "condition": condition,
        "raster_dpi": RASTER_DPI,
        "degradation": asdict(degradation) if degradation else None,
        "opening_balance": format_inr(opening_paise), "opening_balance_paise": opening_paise,
        "closing_balance": format_inr(rows[-1].balance_paise),
        "closing_balance_paise": rows[-1].balance_paise,
        "gap_rows": [{"serial": g.serial, "bank_txn_id": g.bank_txn_id,
                      "gap": format_inr(g.gap_paise), "gap_paise": g.gap_paise,
                      "settlement_id": g.settlement_id, "ground_truth_id": g.ground_truth_id}
                     for g in gaps],
        "rows": entries,
    }


def build_documents(rows: list[BankRow], opening_paise: int, gaps: list[Gap],
                    seed: int, language: str) -> list[Document]:
    """The clean and the scanned document for one seed and language, from one raster."""
    try:
        raster = rasterise(statement_pdf(rows, language, opening_paise=opening_paise))
    except ValueError as exc:
        raise CorpusError(f"seed {seed} {language}: {exc}") from exc

    degradation = draw_degradation(zlib.crc32(f"{seed}:{language}".encode()))
    scan = jpeg_bytes(degrade(raster, degradation), degradation.jpeg_quality)
    pages = {"clean": (image_only_pdf(raster), None),
             "scanned": (image_only_pdf(scan), degradation)}

    documents = []
    for condition in CONDITIONS:
        pdf, damage = pages[condition]
        name = f"seed{seed}_{language}_{condition}"
        key = _key(name, seed, language, condition, rows, opening_paise, gaps, damage)
        documents.append(Document(name, pdf, key))
    return documents


def build_corpus(out: Path, seeds: tuple[int, ...] = SEEDS) -> list[Document]:
    """Write the generator batches, the PDFs and the keys under `out`."""
    out.mkdir(parents=True, exist_ok=True)
    written: list[Document] = []
    for seed in seeds:
        data_dir = out / "data" / f"seed_{seed}"
        generate_batch(seed, data_dir)
        _, _, settlements, rows = load(data_dir)
        if not rows:
            raise CorpusError(f"seed {seed}: the generator produced no bank rows")
        gaps = locate_gaps(rows, Generator.opening_balance_paise, _read_gap_truth(data_dir),
                           {s.settlement_id: s.total_paise for s in settlements})
        for language in LANGUAGES:
            for doc in build_documents(rows, Generator.opening_balance_paise, gaps, seed, language):
                (out / f"{doc.name}.pdf").write_bytes(doc.pdf)
                (out / f"{doc.name}.key.json").write_text(
                    json.dumps(doc.key, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                written.append(doc)
    return written
