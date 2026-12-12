from io import BytesIO
from subprocess import TimeoutExpired
from zipfile import ZipFile

import pytest
from pypdf import PdfReader, PdfWriter

from reflexio_agent.core import documents
from reflexio_agent.interfaces.terminal import read_attachment

pytestmark = pytest.mark.unit


def word_document(body):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            + body
            + "</w:document>",
        )
    return output.getvalue()


def test_extract_pdf_and_read_in_terminal(sample_report, tmp_path):
    path = tmp_path / "Results.PDF"
    path.write_bytes(sample_report)
    text, image = read_attachment(path)
    assert image is None
    assert text == (
        "\n\nAttached document: Results.PDF\n\n"
        "[Page 1]\nWorkshop report\n\n[Page 2]\nBike repairs increased by 20 percent."
    )


def test_pdf_requires_extractable_text_and_no_password(sample_report):
    blank = PdfWriter()
    blank.add_blank_page(width=100, height=100)
    output = BytesIO()
    blank.write(output)
    with pytest.raises(ValueError, match="searchable copy"):
        documents.extract_text(output.getvalue(), ".pdf")

    protected = PdfWriter(clone_from=PdfReader(BytesIO(sample_report)))
    protected.encrypt("test")
    output = BytesIO()
    protected.write(output)
    with pytest.raises(ValueError, match="Unlock"):
        documents.extract_text(output.getvalue(), ".pdf")


def test_extract_word_preserves_paragraphs_and_caps_excerpt():
    body = (
        "<w:p><w:r><w:t>Report</w:t></w:r></w:p><w:p><w:r><w:t>Attendance rose.</w:t></w:r></w:p>"
    )
    assert documents.extract_text(word_document(body), ".docx") == "Report\nAttendance rose."
    long = "<w:p><w:r><w:t>" + "a" * 40_000 + "</w:t></w:r></w:p>"
    excerpt = documents.extract_text(word_document(long), ".docx")
    assert excerpt.startswith("a" * documents.MAX_DOCUMENT_TEXT)
    assert excerpt.endswith("[Only an excerpt of the document was extracted.]")
    with pytest.raises(ValueError, match="no readable text"):
        documents.extract_text(word_document("<w:body/>"), ".docx")


@pytest.mark.parametrize(
    ("payload", "suffix", "message"),
    [
        (b"", ".pdf", "non-empty"),
        (b"bad", ".pdf", "valid PDF"),
        (b"bad", ".docx", "valid PDF or Word"),
        (b"bad", ".mp3", "Word"),
    ],
)
def test_unreadable_document_reports_actionable_error(payload, suffix, message):
    with pytest.raises(ValueError, match=message):
        documents.extract_text(payload, suffix)


def test_document_timeout_and_concurrent_request(sample_report, monkeypatch):
    def timeout(*args, **kwargs):
        raise TimeoutExpired("extract", 15)

    with documents._extract_slot, pytest.raises(ValueError, match="Another document"):
        documents.extract_text(sample_report, ".pdf")
    monkeypatch.setattr(documents.subprocess, "run", timeout)
    with pytest.raises(ValueError, match="too long"):
        documents.extract_text(sample_report, ".pdf")
