"""
Offline tests for the Sarvam Document AI client: how the API key is found and
kept, and how a job is polled. No network, no real key, and the SDK itself is
not needed: the client under test is handed a fake, with a fake clock and a
sleep that only advances it, so nothing waits.
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from docai.client import (  # noqa: E402
    ENV_VAR,
    ExtractionError,
    ExtractionResult,
    SarvamExtractor,
    load_api_key,
)

KEY = "sentinel-key-0123456789-must-never-appear"
SCHEMA = '{"type":"object"}'


# --------------------------------------------------------------------------
# The key
# --------------------------------------------------------------------------

def dotenv(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


def test_key_comes_from_the_environment(tmp_path):
    assert load_api_key(environ={ENV_VAR: KEY}, dotenv_path=tmp_path / "absent.env") == KEY


def test_environment_wins_over_dotenv(tmp_path):
    path = dotenv(tmp_path, f"{ENV_VAR}=from-the-file\n")
    assert load_api_key(environ={ENV_VAR: KEY}, dotenv_path=path) == KEY


@pytest.mark.parametrize("line", [
    f"{ENV_VAR}={KEY}",
    f"export {ENV_VAR}={KEY}",
    f'{ENV_VAR}="{KEY}"',
    f"{ENV_VAR}='{KEY}'",
    f"  {ENV_VAR} = {KEY}  ",
])
def test_key_is_read_from_dotenv(tmp_path, line):
    path = dotenv(tmp_path, f"# a comment\nOTHER=value\n{line}\n")
    assert load_api_key(environ={}, dotenv_path=path) == KEY


def test_only_the_exact_variable_name_matches(tmp_path):
    path = dotenv(tmp_path, f"X_{ENV_VAR}=a\n{ENV_VAR}_2=b\n")
    with pytest.raises(ExtractionError):
        load_api_key(environ={}, dotenv_path=path)


@pytest.mark.parametrize("text", ["", f"{ENV_VAR}=\n", f'{ENV_VAR}=""\n'])
def test_missing_or_empty_key_is_refused_naming_only_the_variable(tmp_path, text):
    path = dotenv(tmp_path, text + "UNRELATED=do-not-echo-this\n")
    with pytest.raises(ExtractionError) as err:
        load_api_key(environ={}, dotenv_path=path)
    assert ENV_VAR in str(err.value)
    assert "do-not-echo-this" not in str(err.value)


# --------------------------------------------------------------------------
# Fakes for the SDK
# --------------------------------------------------------------------------

class FakeModel:
    """Stands in for an SDK response model: attributes plus model_dump."""

    def __init__(self, **fields: Any) -> None:
        self.__dict__.update(fields)

    def model_dump(self, mode: str = "json") -> dict[str, Any]:
        return dict(self.__dict__)


class FakeDocAi:
    def __init__(self, statuses: list[str], result_type: str = "extract") -> None:
        self.statuses = statuses
        self.result_type = result_type
        self.submitted: list[dict[str, Any]] = []
        self.status_calls = 0
        self.results_calls = 0

    def extract(self, **kwargs: Any) -> FakeModel:
        self.submitted.append(kwargs)
        return FakeModel(job_id="job-1", status="pending")

    def get_status(self, job_id: str) -> FakeModel:
        status = self.statuses[min(self.status_calls, len(self.statuses) - 1)]
        self.status_calls += 1
        return FakeModel(job_id=job_id, status=status)

    def get_results(self, job_id: str, format: str | None = None) -> FakeModel:
        self.results_calls += 1
        return FakeModel(type=self.result_type, job_id=job_id, status="completed",
                         usage={"pages_total": 1}, result={"transactions": []},
                         annotations={})


class FakeClient:
    def __init__(self, doc_ai: FakeDocAi) -> None:
        self.doc_ai = doc_ai


class Clock:
    """A clock that only moves when the code under test 'sleeps'."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make(doc_ai: FakeDocAi, clock: Clock, **kwargs: Any) -> SarvamExtractor:
    return SarvamExtractor(KEY, poll_interval_s=2.0, timeout_s=10.0, sleep=clock.sleep,
                           clock=lambda: clock.now, client=FakeClient(doc_ai), **kwargs)


@pytest.fixture
def pdf(tmp_path: Path) -> Path:
    path = tmp_path / "statement.pdf"
    path.write_bytes(b"%PDF-1.4\n% a stand-in, never parsed\n")
    return path


# --------------------------------------------------------------------------
# Polling and submission
# --------------------------------------------------------------------------

def test_polls_until_completed_then_returns_the_result(pdf):
    doc_ai, clock = FakeDocAi(["pending", "running", "completed"]), Clock()
    out = make(doc_ai, clock).extract(pdf, "en-IN", SCHEMA)

    assert isinstance(out, ExtractionResult)
    assert (out.job_id, out.pages, out.result) == ("job-1", 1, {"transactions": []})
    assert doc_ai.status_calls == 3
    assert clock.sleeps == [2.0, 2.0]
    (sent,) = doc_ai.submitted
    assert (sent["language"], sent["mode"], sent["output_format"]) == ("en-IN", "basic", "json")
    assert sent["schema"] == SCHEMA
    assert sent["file"][0][0] == "statement.pdf"


def test_timeout_raises_and_never_resubmits(pdf):
    doc_ai, clock = FakeDocAi(["running"]), Clock()
    with pytest.raises(ExtractionError, match="not resubmitting"):
        make(doc_ai, clock).extract(pdf, "en-IN", SCHEMA)
    assert len(doc_ai.submitted) == 1
    assert doc_ai.results_calls == 0


@pytest.mark.parametrize("status", ["failed", "rejected", "partially_completed"])
def test_a_job_that_did_not_fully_complete_is_refused(pdf, status):
    doc_ai = FakeDocAi([status])
    with pytest.raises(ExtractionError) as err:
        make(doc_ai, Clock()).extract(pdf, "en-IN", SCHEMA)
    assert status in str(err.value)
    assert err.value.details["status"] == status
    assert doc_ai.results_calls == 0


def test_a_result_of_the_wrong_type_is_refused(pdf):
    doc_ai = FakeDocAi(["completed"], result_type="digitise")
    with pytest.raises(ExtractionError, match="unexpected result type"):
        make(doc_ai, Clock()).extract(pdf, "en-IN", SCHEMA)


def test_an_unsupported_language_is_refused_before_any_call(pdf):
    doc_ai = FakeDocAi(["completed"])
    with pytest.raises(ValueError):
        make(doc_ai, Clock()).extract(pdf, "fr-FR", SCHEMA)
    assert doc_ai.submitted == []


@pytest.mark.parametrize("name, content", [
    ("notes.txt", b"%PDF-1.4"),            # wrong extension
    ("fake.pdf", b"<html>not a pdf</html>"),  # right extension, wrong bytes
    ("missing.pdf", None),                 # no such file
])
def test_a_file_that_is_not_a_pdf_is_refused_before_any_call(tmp_path, name, content):
    path = tmp_path / name
    if content is not None:
        path.write_bytes(content)
    doc_ai = FakeDocAi(["completed"])
    with pytest.raises(ExtractionError):
        make(doc_ai, Clock()).extract(path, "en-IN", SCHEMA)
    assert doc_ai.submitted == []


def test_from_raw_rejects_a_payload_that_is_not_an_extract_result():
    with pytest.raises(ExtractionError):
        ExtractionResult.from_raw({"type": "digitise", "documents": []})


# --------------------------------------------------------------------------
# The key stays out of everything the caller can see
# --------------------------------------------------------------------------

def test_the_key_is_not_in_the_extractor_repr_or_state():
    extractor = make(FakeDocAi(["completed"]), Clock())
    assert KEY not in repr(extractor)
    assert KEY not in repr(vars(extractor))


def test_an_sdk_error_is_translated_without_its_headers(pdf):
    api_error = pytest.importorskip("sarvamai.core.api_error")

    class Rejecting(FakeDocAi):
        def extract(self, **kwargs: Any) -> FakeModel:
            raise api_error.ApiError(headers={"api-subscription-key": KEY},
                                     status_code=401, body={"detail": KEY})

    with pytest.raises(ExtractionError) as err:
        make(Rejecting(["completed"]), Clock()).extract(pdf, "en-IN", SCHEMA)

    shown = "".join(traceback.format_exception(type(err.value), err.value, err.value.__traceback__))
    assert str(err.value) == "Sarvam API request failed (HTTP 401)"
    assert KEY not in shown
