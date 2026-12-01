"""
The corpus builder: gap proof, answer keys, and the 18 image-only PDFs.

The small cases use hand-built rows. One test builds the real corpus through the
unmodified generator, for the three real seeds, and checks every file; the gap
rows it expects (serial 13, 1 and 8) are facts about generate_data.py at those
seeds, so a change to the generator that moves them fails here on purpose.

The page itself is checked bit for bit: the image inside each PDF is read back out
and compared with a fresh render of the same rows under the account's true opening
balance. A look at the page cannot catch a wrong opening balance, because the page
looks right either way.
"""

from __future__ import annotations

import csv
import json
import sys
import zlib
from dataclasses import asdict
from pathlib import Path
from typing import NamedTuple

import pytest

pytest.importorskip("fpdf")
pytest.importorskip("uharfbuzz")
pdfium = pytest.importorskip("pypdfium2")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import pypdfium2.raw as pdfium_c  # noqa: E402
from PIL import Image  # noqa: E402

from docai import corpus  # noqa: E402
from docai.corpus import (  # noqa: E402
    CONDITIONS,
    SEEDS,
    CorpusError,
    Gap,
    build_corpus,
    build_documents,
    generate_batch,
    locate_gaps,
)
from docai.degrade import (  # noqa: E402
    Degradation,
    degrade,
    draw_degradation,
    jpeg_bytes,
    rasterise,
)
from docai.render import (  # noqa: E402
    LANGUAGES,
    LOCALES,
    format_inr,
    printed_row,
    statement_pdf,
)
from docai.validate import Code, validate_statement  # noqa: E402
from matcher import BankRow, load  # noqa: E402

OPENING = 25_000_000
GAP = 750_000
SETTLEMENT = "setl_0001"
EXPECTED_GAP_SERIALS = {42: 13, 7: 1, 2026: 8}


def truth_for(bank_id: str) -> dict[str, tuple[str, str]]:
    return {bank_id: (f"GAP_BEFORE_{bank_id}", SETTLEMENT)}


def assert_image_only_one_page(pdf: bytes) -> None:
    document = pdfium.PdfDocument(pdf)
    try:
        assert len(document) == 1
        assert document[0].get_textpage().count_chars() == 0
    finally:
        document.close()
    assert b"/Font" not in pdf


class Embedded(NamedTuple):
    filters: list[str]       # how the PDF stores the image
    pixels: Image.Image      # the image as pdfium decodes it
    stored: bytes            # the stream exactly as stored, undecoded


def embedded_image(pdf: bytes) -> Embedded:
    """The one image an image-only page holds, read back out of the PDF."""
    document = pdfium.PdfDocument(pdf)
    try:
        images = list(document[0].get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]))
        assert len(images) == 1
        image = images[0]
        return Embedded(image.get_filters(),
                        image.get_bitmap(render=False).to_pil().copy(),
                        bytes(image.get_data(decode_simple=False)))
    finally:
        document.close()


def fresh_raster(rows: list[BankRow], language: str) -> Image.Image:
    """The page for `rows` as it should print: under the account's true opening balance."""
    return rasterise(statement_pdf(rows, language, opening_paise=OPENING))


def assert_pdf_holds_the_page(pdf: bytes, key: dict, raster: Image.Image) -> None:
    """The image in `pdf` is `raster` bit for bit, or `raster` with the recorded damage."""
    embedded = embedded_image(pdf)
    if key["condition"] == "clean":
        assert embedded.filters == ["FlateDecode"], key["document"]
        assert embedded.pixels.mode == raster.mode == "L", key["document"]
        assert embedded.pixels.size == raster.size, key["document"]
        assert embedded.pixels.tobytes() == raster.tobytes(), key["document"]
    else:
        damage = Degradation(**key["degradation"])
        assert embedded.filters == ["DCTDecode"], key["document"]
        assert embedded.stored == jpeg_bytes(degrade(raster, damage), damage.jpeg_quality), \
            key["document"]


def assert_chain_holds(key: dict) -> None:
    """Opening + every movement + every missing line is the printed balance, row by row."""
    missing = {g["serial"]: g["gap_paise"] for g in key["gap_rows"]}
    balance = key["opening_balance_paise"]
    for row in key["rows"]:
        balance += missing.get(row["serial"], 0)
        balance += (row["credit_paise"] or 0) - (row["debit_paise"] or 0)
        assert balance == row["balance_paise"], f"row {row['serial']}"
    assert balance == key["closing_balance_paise"]


# --- locate_gaps ------------------------------------------------------------

def test_an_unbroken_chain_has_no_gaps(make_rows):
    rows = make_rows(OPENING, [(100_000, None, 0), (None, 40_000, 0)])
    assert locate_gaps(rows, OPENING, {}, {}) == []


def test_a_gap_between_rows_is_found_and_proven(make_rows):
    rows = make_rows(OPENING, [(100_000, None, 0), (200_000, None, GAP), (None, 5_000, 0)])
    gaps = locate_gaps(rows, OPENING, truth_for("BNK000002"), {SETTLEMENT: GAP})
    assert gaps == [Gap(2, "BNK000002", GAP, SETTLEMENT, "GAP_BEFORE_BNK000002")]


def test_a_gap_before_the_first_row_needs_the_true_opening_balance(make_rows):
    rows = make_rows(OPENING, [(100_000, None, GAP), (200_000, None, 0)])
    gaps = locate_gaps(rows, OPENING, truth_for("BNK000001"), {SETTLEMENT: GAP})
    assert [(g.serial, g.gap_paise) for g in gaps] == [(1, GAP)]
    # Taking the opening from row 1, as a reader of the page would, hides it.
    derived = rows[0].balance_paise - rows[0].movement_paise
    assert locate_gaps(rows, derived, {}, {}) == []


@pytest.mark.parametrize("truth_row, totals, reason", [
    (None, {}, "ground truth"),                              # a jump the generator never planted
    ("BNK000003", {SETTLEMENT: GAP}, "ground truth"),        # planted at another row
    ("BNK000002", {SETTLEMENT: GAP + 1}, "totals"),          # wrong amount
    ("BNK000002", {}, "totals"),                             # settlement unknown
])
def test_a_gap_the_sources_disagree_on_is_refused(make_rows, truth_row, totals, reason):
    rows = make_rows(OPENING, [(100_000, None, 0), (200_000, None, GAP), (None, 5_000, 0)])
    truth = truth_for(truth_row) if truth_row else {}
    with pytest.raises(CorpusError, match=reason):
        locate_gaps(rows, OPENING, truth, totals)


def test_a_planted_gap_with_no_balance_jump_is_refused(make_rows):
    rows = make_rows(OPENING, [(100_000, None, 0), (200_000, None, 0)])
    with pytest.raises(CorpusError, match="ground truth"):
        locate_gaps(rows, OPENING, truth_for("BNK000002"), {SETTLEMENT: GAP})


# --- one seed, three languages ----------------------------------------------

@pytest.fixture(scope="module")
def built(make_rows):
    rows = make_rows(OPENING, [(100_000, None, GAP), (200_000, None, 0), (None, 5_000, 0)])
    gaps = [Gap(1, "BNK000001", GAP, SETTLEMENT, "GAP_BEFORE_BNK000001")]
    return rows, gaps, {code: build_documents(rows, OPENING, gaps, 7, code) for code in LANGUAGES}


@pytest.mark.parametrize("code", LANGUAGES)
def test_each_language_gives_a_clean_and_a_scanned_image_only_document(built, code):
    _, _, documents = built
    clean, scanned = documents[code]
    assert [clean.name, scanned.name] == [f"seed7_{code}_clean", f"seed7_{code}_scanned"]
    for doc in (clean, scanned):
        assert_image_only_one_page(doc.pdf)
    assert b"/DCTDecode" in scanned.pdf and b"/DCTDecode" not in clean.pdf
    assert clean.pdf != scanned.pdf


@pytest.mark.parametrize("code", LANGUAGES)
def test_the_key_records_exactly_what_was_printed(built, code):
    rows, _, documents = built
    key = documents[code][0].key
    assert (key["document"], key["seed"], key["language"], key["condition"]) == \
        (f"seed7_{code}_clean", 7, code, "clean")
    assert key["opening_balance"] == "2,50,000.00" and key["opening_balance_paise"] == OPENING
    # 2,50,000.00 + 7,500.00 missing + 1,000.00 + 2,000.00 - 50.00
    assert key["closing_balance"] == "2,60,450.00"
    assert [e["serial"] for e in key["rows"]] == [1, 2, 3]
    for entry, row in zip(key["rows"], rows, strict=True):
        cells = printed_row(entry["serial"], row, LOCALES[code])
        assert (entry["date"], entry["narration"], entry["balance"]) == \
            (cells[1], cells[2], cells[6])
        assert entry["ref_no"] == (cells[3] or None)
        assert entry["debit"] == (cells[4] or None) and entry["credit"] == (cells[5] or None)
        assert entry["date_iso"] == row.value_date.isoformat()
        assert entry["bank_txn_id"] == row.bank_txn_id
    assert key["rows"][2]["debit"] == "50.00" and key["rows"][2]["credit"] is None
    assert key["rows"][2]["ref_no"] is None


@pytest.mark.parametrize("code", LANGUAGES)
def test_the_key_says_where_the_gap_is_and_the_chain_holds(built, code):
    key = built[2][code][0].key
    assert key["gap_rows"] == [{
        "serial": 1, "bank_txn_id": "BNK000001", "gap": "7,500.00", "gap_paise": GAP,
        "settlement_id": SETTLEMENT, "ground_truth_id": "GAP_BEFORE_BNK000001"}]
    assert_chain_holds(key)


def test_only_scanned_keys_carry_the_damage_and_each_document_has_its_own(built):
    seeds = set()
    for code in LANGUAGES:
        clean, scanned = built[2][code]
        assert clean.key["degradation"] is None
        expected = draw_degradation(zlib.crc32(f"7:{code}".encode()))
        assert scanned.key["degradation"] == asdict(expected)
        assert scanned.key["raster_dpi"] == 150
        seeds.add(expected.seed)
    assert len(seeds) == len(LANGUAGES)


@pytest.mark.parametrize("code", LANGUAGES)
def test_each_document_holds_exactly_the_page_rendered_from_its_rows(built, code):
    rows, _, documents = built
    raster = fresh_raster(rows, code)
    for doc in documents[code]:
        assert_pdf_holds_the_page(doc.pdf, doc.key, raster)


@pytest.mark.parametrize("code", LANGUAGES)
def test_the_page_check_can_tell_a_row_one_opening_from_the_true_one(built, code):
    # The rows have a missing line before row 1, so an opening worked back from row 1 is
    # wrong. If the check could not see that, it would prove nothing about the real files.
    rows, _, documents = built
    derived = rows[0].balance_paise - rows[0].movement_paise
    assert derived == OPENING + GAP
    wrong = rasterise(statement_pdf(rows, code, opening_paise=derived))
    clean = embedded_image(documents[code][0].pdf)
    assert clean.pixels.size == wrong.size
    assert clean.pixels.tobytes() != wrong.tobytes()
    with pytest.raises(AssertionError):
        assert_pdf_holds_the_page(documents[code][0].pdf, documents[code][0].key, wrong)
    with pytest.raises(AssertionError):
        assert_pdf_holds_the_page(documents[code][1].pdf, documents[code][1].key, wrong)


def test_building_twice_gives_identical_files(built):
    rows, gaps, documents = built
    again = build_documents(rows, OPENING, gaps, 7, "hi")
    assert [(d.pdf, d.key) for d in again] == [(d.pdf, d.key) for d in documents["hi"]]


def test_a_cell_that_cannot_stay_on_one_line_stops_the_build(make_rows):
    row = make_rows(OPENING, [(100_000, None, 0)])[0]
    wide = BankRow(row.bank_txn_id, row.value_date, "X" * 200, row.credit_paise,
                   row.debit_paise, row.balance_paise, row.utr)
    with pytest.raises(CorpusError, match="does not fit"):
        build_documents([wide], OPENING, [], 7, "en")


def test_a_failing_generator_is_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(corpus, "_GENERATOR", tmp_path / "missing.py")
    with pytest.raises(CorpusError, match="generate_data.py --seed 7 failed"):
        generate_batch(7, tmp_path / "data")


# --- the real corpus --------------------------------------------------------

@pytest.fixture(scope="module")
def real_corpus(tmp_path_factory):
    out = tmp_path_factory.mktemp("corpus")
    return out, build_corpus(out)


def test_the_real_corpus_is_eighteen_documents_with_keys(real_corpus):
    out, documents = real_corpus
    expected = {f"seed{s}_{lang}_{cond}"
                for s in SEEDS for lang in LANGUAGES for cond in CONDITIONS}
    assert len(documents) == 18 and {d.name for d in documents} == expected
    assert {p.name for p in out.glob("*.pdf")} == {f"{n}.pdf" for n in expected}
    assert {p.name for p in out.glob("*.key.json")} == {f"{n}.key.json" for n in expected}
    for doc in documents:
        assert (out / f"{doc.name}.pdf").read_bytes() == doc.pdf
        assert_image_only_one_page(doc.pdf)
        on_disk = json.loads((out / f"{doc.name}.key.json").read_text(encoding="utf-8"))
        assert on_disk == doc.key
    # Written as readable text, so a person can compare a key with the page by eye.
    assert "अगस्त" in (out / "seed42_hi_clean.key.json").read_text(encoding="utf-8")


def test_every_real_key_has_the_proven_gap_and_a_valid_chain(real_corpus):
    out, documents = real_corpus
    for doc in documents:
        key = doc.key
        assert key["opening_balance"] == "2,50,000.00"
        assert [g["serial"] for g in key["gap_rows"]] == [EXPECTED_GAP_SERIALS[key["seed"]]]
        assert_chain_holds(key)

        with (out / "data" / f"seed_{key['seed']}" / "settlements.csv").open(
                encoding="utf-8-sig", newline="") as f:
            totals = {r["settlement_id"]: int(r["total_paise"]) for r in csv.DictReader(f)}
        gap = key["gap_rows"][0]
        assert totals[gap["settlement_id"]] == gap["gap_paise"]


def test_languages_and_conditions_differ_only_in_how_the_same_rows_are_shown(real_corpus):
    _, documents = real_corpus
    for seed in SEEDS:
        same_rows = {tuple((r["bank_txn_id"], r["date_iso"], r["narration"], r["ref_no"],
                            r["debit_paise"], r["credit_paise"], r["balance_paise"])
                           for r in d.key["rows"])
                     for d in documents if d.key["seed"] == seed}
        assert len(same_rows) == 1


def real_rows(out: Path, seed: int) -> list[BankRow]:
    return load(out / "data" / f"seed_{seed}")[3]


def read_key(out: Path, name: str) -> dict:
    return json.loads((out / f"{name}.key.json").read_text(encoding="utf-8"))


def test_every_real_pdf_holds_the_page_rendered_with_the_true_opening(real_corpus):
    out, _ = real_corpus
    pdfs = sorted(out.glob("*.pdf"))
    assert len(pdfs) == 18
    rasters: dict[tuple[int, str], Image.Image] = {}
    for path in pdfs:
        key = read_key(out, path.stem)
        assert key["opening_balance_paise"] == OPENING
        which = (key["seed"], key["language"])
        if which not in rasters:
            rasters[which] = fresh_raster(real_rows(out, key["seed"]), key["language"])
        assert_pdf_holds_the_page(path.read_bytes(), key, rasters[which])


def test_only_seed_7_opens_differently_when_the_opening_is_worked_back_from_row_one(real_corpus):
    # Why seed 7 is the file that tests the opening balance: it is the one whose first
    # printed row already follows a missing statement line.
    out, _ = real_corpus
    for seed in SEEDS:
        first = real_rows(out, seed)[0]
        derived = first.balance_paise - first.movement_paise
        assert (derived != OPENING) == (seed == 7), seed
        assert (derived - OPENING == 2_106_393) == (seed == 7), seed


@pytest.mark.parametrize("code", LANGUAGES)
def test_seed_7_would_print_a_different_page_if_the_opening_came_from_row_one(real_corpus, code):
    out, _ = real_corpus
    rows = real_rows(out, 7)
    wrong = rasterise(statement_pdf(
        rows, code, opening_paise=rows[0].balance_paise - rows[0].movement_paise))
    clean = embedded_image((out / f"seed7_{code}_clean.pdf").read_bytes())
    assert clean.pixels.size == wrong.size
    assert clean.pixels.tobytes() != wrong.tobytes()


# --- the validator on the real keys -----------------------------------------

def extraction_from_key(key: dict) -> dict:
    """What a reader that read the page perfectly would hand the validator: the key's
    printed cells, in the response shape the validator takes."""
    return {
        "opening_balance": f"INR {key['opening_balance']}",
        "closing_balance": f"INR {key['closing_balance']}",
        "transactions": [
            {"serial": str(r["serial"]), "date": r["date"], "narration": r["narration"],
             "ref_no": r["ref_no"], "debit": r["debit"], "credit": r["credit"],
             "balance": r["balance"]}
            for r in key["rows"]],
    }


def test_the_validator_flags_a_gap_before_the_first_row(real_corpus):
    # Seed 7 loses a settlement line before its first printed row. The only thing that
    # can show it is the printed opening balance, so the first row must be the one flagged.
    out, _ = real_corpus
    key = read_key(out, "seed7_en_clean")
    assert [(g["serial"], g["gap_paise"]) for g in key["gap_rows"]] == [(1, 2_106_393)]

    result = validate_statement(extraction_from_key(key))
    assert result.extracted == 15
    assert len(result.accepted) == 15 and result.quarantined == () and result.problems == ()
    assert [(row.index, row.serial, [(f.code, f.gap_paise) for f in row.flags])
            for row in result.flagged] == [(1, "1", [(Code.CHAIN_BREAK, 2_106_393)])]


def test_a_first_row_gap_is_invisible_when_the_opening_is_worked_back_from_row_one(real_corpus):
    # The failure the true opening balance exists to prevent, shown on the validator's side.
    out, _ = real_corpus
    key = read_key(out, "seed7_en_clean")
    first = key["rows"][0]
    derived = first["balance_paise"] - (first["credit_paise"] or 0) + (first["debit_paise"] or 0)
    extraction = extraction_from_key(key)

    extraction["opening_balance"] = f"INR {format_inr(derived)}"
    result = validate_statement(extraction)
    assert len(result.accepted) == 15 and result.flagged == () and result.problems == ()

    extraction["opening_balance"] = None
    result = validate_statement(extraction)
    assert [p.code for p in result.problems] == [Code.OPENING_UNREADABLE]
    assert [(r.serial, [f.code for f in r.flags]) for r in result.flagged] == \
        [("1", [Code.CHAIN_UNVERIFIED])]


@pytest.mark.parametrize("seed, serial, gap_paise, row_count", [
    (42, 13, 722_729, 17),
    (7, 1, 2_106_393, 15),
    (2026, 8, 1_310_392, 18),
])
def test_the_validator_finds_each_seeds_planted_gap_and_nothing_else(
        real_corpus, seed, serial, gap_paise, row_count):
    out, _ = real_corpus
    key = read_key(out, f"seed{seed}_en_clean")
    assert [(g["serial"], g["gap_paise"]) for g in key["gap_rows"]] == [(serial, gap_paise)]

    result = validate_statement(extraction_from_key(key))
    assert result.extracted == row_count and len(result.accepted) == row_count
    assert result.quarantined == () and result.problems == ()
    assert [(row.serial, [(f.code, f.gap_paise) for f in row.flags])
            for row in result.flagged] == [(str(serial), [(Code.CHAIN_BREAK, gap_paise)])]
