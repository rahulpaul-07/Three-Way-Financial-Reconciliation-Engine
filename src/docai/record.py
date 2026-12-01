"""
Record Sarvam Extract responses for the test corpus, one saved file per document.

This is the one place that spends money, so everything that decides what to send is
a plain function that can be checked offline: `plan_record` lists the files and what
they should cost, `run_record` sends them one at a time, and the command puts a typed
"yes" between the two. The rules it keeps:

- The plan (files, pages, expected cost) is printed before anything is sent.
- The language goes with every file (en-IN, hi-IN, bn-IN). The mode is the client's
  fixed basic mode; nothing here can ask for another, and a response that says a
  different mode ran stops the run.
- A file that already has a saved response is never sent again.
- The first failed or partial job stops the run. Nothing is retried, because every
  submission is billed.
- Each response is saved as the API returned it, the moment it arrives, and nothing
  is scored here. The API key is not in this module at all: the extractor it is
  handed holds it.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import pypdfium2 as pdfium

from docai.client import MODE, ExtractionError, ExtractionResult
from docai.corpus import CONDITIONS
from docai.render import format_inr

# The corpus names a language "hi"; the API wants "hi-IN".
API_LANGUAGES = {"en": "en-IN", "hi": "hi-IN", "bn": "bn-IN"}

# Document AI: Extract, basic mode, per page, excluding GST. Read from the pricing page
# on 2026-11-29. The API reports pages but never a price, so a changed rate would show
# up here only when someone updates this number.
PAGE_PAISE = 100
PRICING_URL = "https://docs.sarvam.ai/api/getting-started/pricing"

_RESPONSE_SUFFIX = ".response.json"


class RecordError(Exception):
    """The run cannot go ahead or cannot be reported; the message says why."""


class Extractor(Protocol):
    def extract(self, pdf_path: Path, language: str, schema_json: str) -> ExtractionResult: ...


@dataclass(frozen=True)
class Item:
    name: str            # file stem, e.g. seed7_hi_scanned
    pdf: Path
    seed: int
    language: str        # the API's code, e.g. hi-IN
    condition: str
    pages: int           # counted from the PDF itself
    key_rows: int        # rows the answer key says the page prints
    response: Path       # where its saved response goes


@dataclass(frozen=True)
class Plan:
    items: tuple[Item, ...]      # every document, in corpus order
    pending: tuple[Item, ...]    # no saved response yet: these would be sent
    recorded: tuple[Item, ...]   # a saved response exists: these are never sent again

    @property
    def pages(self) -> int:
        return sum(item.pages for item in self.pending)

    @property
    def cost_paise(self) -> int:
        return self.pages * PAGE_PAISE


@dataclass(frozen=True)
class Stop:
    """Why a run ended before every file was sent."""

    item: Item
    reason: str
    details: dict[str, Any] | None   # job data the server returned, never the request
    saved: bool                      # whether a response for `item` was saved
    unsent: int                      # files after `item` that were not sent


@dataclass(frozen=True)
class Row:
    item: Item
    extracted: int | None    # None: the response had no transactions list
    pages: int | None        # the response's own page count


# --------------------------------------------------------------------------
# The plan
# --------------------------------------------------------------------------

def _page_count(pdf: Path) -> int:
    try:
        document = pdfium.PdfDocument(pdf)
    except (pdfium.PdfiumError, OSError) as exc:
        raise RecordError(f"{pdf.name}: cannot read it as a PDF ({type(exc).__name__})") from exc
    try:
        return len(document)
    finally:
        document.close()


def _read_key(pdf: Path) -> dict[str, Any]:
    path = pdf.with_name(f"{pdf.stem}.key.json")
    try:
        key = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:    # ValueError: bad JSON or bad UTF-8
        raise RecordError(f"{pdf.name}: cannot read its key {path.name} "
                          f"({type(exc).__name__})") from exc
    if not isinstance(key, dict) or key.get("document") != pdf.stem:
        raise RecordError(f"{pdf.name}: its key does not describe this document")
    return key


def _item(pdf: Path, out_dir: Path) -> Item:
    key = _read_key(pdf)
    seed, language = key.get("seed"), key.get("language")
    condition, rows = key.get("condition"), key.get("rows")
    if (not isinstance(seed, int) or not isinstance(language, str)
            or language not in API_LANGUAGES or condition not in CONDITIONS
            or not isinstance(rows, list)):
        raise RecordError(f"{pdf.name}: its key has an unusable seed, language, condition "
                          "or rows")
    return Item(pdf.stem, pdf, seed, API_LANGUAGES[language], condition, _page_count(pdf),
                len(rows), out_dir / f"{pdf.stem}{_RESPONSE_SUFFIX}")


def _corpus_order(item: Item) -> tuple[int, int, int]:
    languages = list(API_LANGUAGES.values())
    return item.seed, languages.index(item.language), CONDITIONS.index(item.condition)


def plan_record(corpus_dir: Path, out_dir: Path) -> Plan:
    """Read the corpus and say what would be sent. Sends nothing, reads no key."""
    if not corpus_dir.is_dir():
        raise RecordError(f"no corpus folder at {corpus_dir}; build one with the corpus command")
    pdfs = sorted(corpus_dir.glob("*.pdf"))
    if not pdfs:
        raise RecordError(f"no PDFs in {corpus_dir}; build them with the corpus command")
    items = tuple(sorted((_item(pdf, out_dir) for pdf in pdfs), key=_corpus_order))
    return Plan(items,
                tuple(i for i in items if not i.response.exists()),
                tuple(i for i in items if i.response.exists()))


def format_plan(plan: Plan, out_dir: Path) -> str:
    lines = ["Sarvam Document AI Extract, basic mode.",
             f"Responses are saved to {out_dir}, one file per document.", ""]
    if plan.pending:
        lines.append(f"To send ({len(plan.pending)} files):")
        lines += [f"  {i.pdf.name:<28} {i.language}   {i.pages} page{'s' if i.pages != 1 else ''}"
                  for i in plan.pending]
    if plan.recorded:
        if plan.pending:
            lines.append("")
        lines.append(f"Already recorded, never sent again ({len(plan.recorded)} files):")
        lines += [f"  {i.pdf.name}" for i in plan.recorded]
    if plan.pending:
        lines += ["", f"Expected pages: {plan.pages}",
                  f"Expected cost:  Rs {format_inr(plan.cost_paise)}, at Rs "
                  f"{format_inr(PAGE_PAISE)} per page (basic mode, excluding GST; "
                  f"rate from {PRICING_URL})",
                  "The API reports pages, not a price: the cost is the published rate "
                  "times the page count."]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------

def _incomplete(item: Item, extraction: ExtractionResult) -> str | None:
    """Why a job that came back 'completed' still should not be trusted, or None."""
    raw = extraction.raw
    mode = raw.get("mode")
    # Advanced mode costs 2.5 times as much; the response says which mode actually ran.
    if isinstance(mode, dict) and (mode.get("requested") != MODE or mode.get("ran") != MODE):
        return (f"the job ran in mode {mode.get('ran')!r} (requested {mode.get('requested')!r}); "
                f"only {MODE} mode is allowed")
    usage = raw.get("usage")
    if not isinstance(usage, dict):
        return "the response has no usage block, so its page counts cannot be checked"
    total = usage.get("pages_total")
    if (usage.get("pages_succeeded") != total or usage.get("pages_failed")
            or usage.get("pages_discarded")):
        return (f"partial job: {usage.get('pages_succeeded')!r} of {total!r} pages succeeded, "
                f"{usage.get('pages_failed')!r} failed, {usage.get('pages_discarded')!r} discarded")
    for document in raw.get("documents") or []:
        if isinstance(document, dict) and (document.get("partial") or document.get("failed_pages")):
            return (f"partial job: {document.get('filename')!r} is marked partial, "
                    f"failed pages {document.get('failed_pages')!r}")
    if total != item.pages:
        return f"the job reports {total!r} pages for a file of {item.pages}"
    return None


def _save(item: Item, raw: dict[str, Any]) -> None:
    """Write the response as received. Through a temporary file, so an interrupted
    write can never leave something that looks like a recorded response."""
    partial = item.response.with_name(item.response.name + ".part")
    try:
        item.response.parent.mkdir(parents=True, exist_ok=True)
        partial.write_text(json.dumps(raw, indent=2, ensure_ascii=False), encoding="utf-8")
        partial.replace(item.response)
    except OSError as exc:
        raise RecordError(f"{item.name}: job {raw.get('job_id')!r} came back but its response "
                          f"could not be saved ({type(exc).__name__})") from exc


def _refuse_if_recorded(item: Item) -> None:
    if item.response.exists():
        raise RecordError(f"{item.name} already has a saved response; not sending it again")


def run_record(items: Iterable[Item], extractor: Extractor, schema_json: str, *,
               on_send: Callable[[Item, int, int], None] | None = None) -> Stop | None:
    """Send `items` in order. Returns why it stopped, or None when every file was sent.

    Stops at the first job that failed, came back partial or reports unexpected page
    counts, and never retries. A response that came back is saved before it is judged.
    """
    todo = list(items)
    for item in todo:       # before anything is sent, so a bad list cannot cause a half run
        _refuse_if_recorded(item)
    for number, item in enumerate(todo, start=1):
        _refuse_if_recorded(item)       # again: the run is slow and a file may appear meanwhile
        if on_send:
            on_send(item, number, len(todo))
        unsent = len(todo) - number
        try:
            extraction = extractor.extract(item.pdf, item.language, schema_json)
        except ExtractionError as exc:
            return Stop(item, str(exc), exc.details, saved=False, unsent=unsent)
        _save(item, extraction.raw)
        problem = _incomplete(item, extraction)
        if problem:
            return Stop(item, problem, None, saved=True, unsent=unsent)
    return None


def format_stop(stop: Stop) -> str:
    item = stop.item
    lines = [f"Stopped at {item.pdf.name} ({item.language}, {item.condition}): {stop.reason}"]
    if stop.details:
        lines.append(json.dumps(stop.details, indent=2, ensure_ascii=False))
    if stop.saved:
        lines.append(f"Its response was saved to {item.response}. It counts as recorded, so "
                     "a rerun skips it; delete that file to send this document again.")
    else:
        lines.append("No response was saved for it. Sarvam may still have billed the job, so "
                     "check the job in the Sarvam dashboard first: running record again would "
                     "send this file again and bill it again.")
    lines.append(f"Nothing was retried. {stop.unsent} later file"
                 f"{'' if stop.unsent == 1 else 's'} not sent.")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# The table
# --------------------------------------------------------------------------

def _read_response(item: Item) -> ExtractionResult:
    try:
        raw = json.loads(item.response.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ExtractionError("not an object")
        return ExtractionResult.from_raw(raw)
    except (OSError, ValueError, ExtractionError) as exc:
        raise RecordError(f"cannot read the saved response {item.response.name} "
                          f"({type(exc).__name__})") from exc


def load_rows(items: Iterable[Item]) -> list[Row]:
    """One row per item that has a saved response, read back from disk."""
    rows = []
    for item in items:
        if not item.response.is_file():
            continue
        extraction = _read_response(item)
        transactions = extraction.result.get("transactions")
        rows.append(Row(item, len(transactions) if isinstance(transactions, list) else None,
                        extraction.pages))
    return rows


def format_table(rows: list[Row]) -> str:
    """Counts only. Whether the rows are right is a separate step."""
    table = [("file", "language", "condition", "rows extracted", "rows in key", "pages billed")]
    for row in rows:
        table.append((row.item.name, row.item.language, row.item.condition,
                      "no list" if row.extracted is None else str(row.extracted),
                      str(row.item.key_rows),
                      "unknown" if row.pages is None else str(row.pages)))
    widths = [max(len(line[col]) for line in table) for col in range(len(table[0]))]
    return "\n".join("  ".join(cell.ljust(width) for cell, width in zip(line, widths, strict=True))
                     .rstrip() for line in table)
