"""
Live client for Sarvam Document AI "Extract".

One job is: submit the PDF with a schema, poll until the job reaches a terminal
status, fetch the result. Nothing here retries on its own, because every
submission is billed per page; a failure is raised to the caller, who decides.

The API key is passed to the SDK and kept nowhere else: not on this object, not
in a repr, not in an error message. SDK errors carry response headers in their
text, so they are translated to an ExtractionError holding the status code only.
Advanced mode costs 2.5x basic and is deliberately not exposed.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ENV_VAR = "SARVAM_API_KEY"
DEFAULT_DOTENV = Path(__file__).resolve().parents[2] / ".env"

# Always sent explicitly: the API's default is a generic Indic OCR mode.
LANGUAGES = frozenset({"en-IN", "hi-IN", "bn-IN"})
MODE = "basic"

TERMINAL_STATUSES = frozenset({"completed", "partially_completed", "failed", "rejected"})

# A statement page is tens of kilobytes. The cap only stops the wrong file
# (a photo album, a disk image) being uploaded to a third party by mistake.
MAX_PDF_BYTES = 10 * 1024 * 1024
_PDF_MAGIC = b"%PDF-"


class ExtractionError(Exception):
    """A failure the caller can report. The message never holds the API key,
    request headers or file contents; `details` is server-provided job data."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.details = details


# --------------------------------------------------------------------------
# The key
# --------------------------------------------------------------------------

def _dotenv_value(path: Path, name: str) -> str:
    """One variable from a .env file. Only `NAME=value`, optionally quoted and
    optionally prefixed with `export`; no interpolation, no inline comments."""
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ExtractionError(f"could not read {path.name}") from exc
    for line in text.splitlines():
        line = line.strip().removeprefix("export ").strip()
        if line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        if key.strip() == name:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            return value.strip()
    return ""


def load_api_key(*, environ: Mapping[str, str] | None = None,
                 dotenv_path: Path | None = None) -> str:
    """The process environment first, then the repo's .env."""
    env = os.environ if environ is None else environ
    key = env.get(ENV_VAR, "").strip()
    if not key:
        key = _dotenv_value(DEFAULT_DOTENV if dotenv_path is None else dotenv_path, ENV_VAR)
    if not key:
        raise ExtractionError(
            f"{ENV_VAR} is not set: export it, or add it to .env (see .env.example)")
    return key


# --------------------------------------------------------------------------
# The result
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class ExtractionResult:
    job_id: str
    pages: int | None
    result: dict[str, Any]
    annotations: dict[str, Any]
    raw: dict[str, Any]

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> ExtractionResult:
        """Rebuild from a saved `raw` payload, so a recorded response can be
        replayed without a network call."""
        if raw.get("type") != "extract" or not isinstance(raw.get("result"), dict):
            raise ExtractionError("the payload is not an Extract result")
        usage = raw.get("usage") or {}
        return cls(job_id=str(raw.get("job_id", "")), pages=usage.get("pages_total"),
                   result=raw["result"], annotations=raw.get("annotations") or {}, raw=raw)


# --------------------------------------------------------------------------
# The call
# --------------------------------------------------------------------------

def _check_pdf(path: Path) -> None:
    if not path.is_file() or path.suffix.lower() != ".pdf":
        raise ExtractionError(f"not a PDF file: {path.name}")
    if path.stat().st_size > MAX_PDF_BYTES:
        raise ExtractionError(f"{path.name} is larger than {MAX_PDF_BYTES // (1024 * 1024)} MB")
    with path.open("rb") as fh:
        if fh.read(len(_PDF_MAGIC)) != _PDF_MAGIC:
            raise ExtractionError(f"{path.name} does not start with a PDF header")


def _make_client(api_key: str) -> Any:
    try:
        from sarvamai import SarvamAI
    except ImportError as exc:
        raise ExtractionError(
            "the sarvamai package is not installed: pip install -r requirements-docai.txt"
        ) from exc
    return SarvamAI(api_subscription_key=api_key)


def _transport_errors() -> tuple[type[BaseException], ...]:
    """The SDK's HTTP-status error and the HTTP library's network errors. Looked
    up on demand so importing this module needs neither; without the SDK there
    is nothing of its to catch, and an injected test client raises its own."""
    try:
        from httpx import HTTPError
        from sarvamai.core.api_error import ApiError
    except ImportError:
        return ()
    return ApiError, HTTPError


def _describe(exc: BaseException) -> str:
    status = getattr(exc, "status_code", None)
    if status is not None:
        return f"Sarvam API request failed (HTTP {status})"
    return f"Sarvam API request failed ({type(exc).__name__})"


class SarvamExtractor:
    def __init__(self, api_key: str, *, poll_interval_s: float = 2.0, timeout_s: float = 180.0,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic,
                 client: Any = None) -> None:
        """`sleep`, `clock` and `client` are injectable so polling can be tested
        without waiting and without the SDK."""
        self._client = client if client is not None else _make_client(api_key)
        self._poll_interval_s = poll_interval_s
        self._timeout_s = timeout_s
        self._sleep = sleep
        self._clock = clock

    def __repr__(self) -> str:
        return f"SarvamExtractor(mode={MODE!r})"

    def extract(self, pdf_path: Path, language: str, schema_json: str) -> ExtractionResult:
        if language not in LANGUAGES:
            raise ValueError(f"language must be one of {sorted(LANGUAGES)}")
        _check_pdf(pdf_path)
        try:
            job_id = self._submit(pdf_path, language, schema_json)
            self._wait(job_id)
            response = self._client.doc_ai.get_results(job_id, format="json")
        except _transport_errors() as exc:
            raise ExtractionError(_describe(exc)) from None
        if getattr(response, "type", None) != "extract":
            raise ExtractionError(f"job {job_id} returned an unexpected result type")
        return ExtractionResult.from_raw(response.model_dump(mode="json"))

    def _submit(self, pdf_path: Path, language: str, schema_json: str) -> str:
        with pdf_path.open("rb") as fh:
            job = self._client.doc_ai.extract(
                file=[(pdf_path.name, fh, "application/pdf")], schema=schema_json,
                language=language, output_format="json", mode=MODE)
        return str(job.job_id)

    def _wait(self, job_id: str) -> None:
        deadline = self._clock() + self._timeout_s
        while True:
            status = self._client.doc_ai.get_status(job_id)
            if status.status in TERMINAL_STATUSES:
                break
            if self._clock() >= deadline:
                raise ExtractionError(
                    f"job {job_id} was still {status.status!r} after {self._timeout_s:.0f}s; "
                    "not resubmitting, because each submission is billed")
            self._sleep(self._poll_interval_s)
        # A partial result is refused: a missing page is a missing statement
        # line, and the caller must not mistake it for a complete extraction.
        if status.status != "completed":
            raise ExtractionError(f"job {job_id} ended with status {status.status!r}",
                                  details=status.model_dump(mode="json"))
