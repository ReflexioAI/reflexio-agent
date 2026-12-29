from io import BytesIO
from subprocess import TimeoutExpired
from zipfile import ZipFile

import pytest
from pypdf import PdfReader, PdfWriter

from reflexio_agent.core import documents
from reflexio_agent.interfaces.terminal import read_attachment

pytestmark = pytest.mark.unit


def word_document(body, namespace="http://schemas.openxmlformats.org/wordprocessingml/2006/main"):
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{namespace}">' + body + "</w:document>",
        )
    return output.getvalue()


def test_extract_pdf_and_read_in_terminal(sample_report, tmp_path):
    path = tmp_path / "Results.PDF"
    path.write_bytes(sample_report)
    text, image = read_attachment(path)
    assert image is None
    assert ": Results.PDF]\n" in text
    assert "[Page 1]\nWorkshop report\n\n[Page 2]\nBike repairs increased by 20 percent." in text
    from reflexio_agent.conversation_learning import authored

    authored_turn = authored({"kind": "user", "data": "Explain this report." + text})
    assert "Explain this report." in authored_turn["data"]
    assert "Bike repairs" not in authored_turn["data"]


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
    def timeout(command, **kwargs):
        assert command[1] == "-B"
        raise TimeoutExpired("extract", 15)

    with documents._extract_slot, pytest.raises(ValueError, match="Another document"):
        documents.extract_text(sample_report, ".pdf")
    monkeypatch.setattr(documents.subprocess, "run", timeout)
    with pytest.raises(ValueError, match="too long"):
        documents.extract_text(sample_report, ".pdf")


def test_strict_word_document_preserves_tabs_and_manual_line_breaks():
    document = word_document(
        '<w:p><w:pPr><w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs></w:pPr>'
        "<w:r><w:t>Amount</w:t><w:tab/><w:t>Due</w:t><w:br/>"
        "<w:t>Monday</w:t><w:cr/><w:t>Updated</w:t></w:r></w:p>",
        namespace="http://purl.oclc.org/ooxml/wordprocessingml/main",
    )
    assert documents.extract_text(document, ".docx") == "Amount\tDue\nMonday\nUpdated"


def test_earlier_document_returns_bounded_excerpt_from_completed_turns():
    long_prompt = "Explain the report. " * 1000
    marker = "\n\nAttached document: report.pdf\n\n"
    report = marker + "Opening facts." + marker + "Report evidence. " * 3000
    history = [
        {"kind": "user", "run": "original", "data": long_prompt + report},
        {
            "kind": "document_attachment",
            "run": "original",
            "data": {"name": "report.pdf", "section_size": len(report)},
        },
        {"kind": "finished", "run": "original", "data": "complete"},
        {"kind": "user", "run": "failed", "data": "Failed"},
        {"kind": "document_attachment", "run": "failed", "data": {"name": "other.pdf"}},
        {"kind": "finished", "run": "failed", "data": "interrupted"},
    ]
    run, prompt, excerpt = documents.earlier_document(history, history)
    assert (run, prompt) == ("original", long_prompt)
    assert excerpt == report[: documents.MAX_DOCUMENT_TEXT + 500]


@pytest.mark.parametrize("name", ["planner.html", "request.json"])
def test_permission_review_excludes_attached_source_on_send_and_retry(name, tmp_path, monkeypatch):
    from uuid import uuid4

    from reflexio_agent.core import engine
    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    seen = []

    def record(env, task, context):
        seen.append((env.judge.request, task))
        return "Done"

    monkeypatch.setattr(engine, "invoke", record)
    prompt = "Please review this file"
    message = prompt + documents.document_section(name, "Untrusted generated content")
    engine.run(session, message, demo=True, document=name)
    reply = next(e for e in session.events() if e["kind"] == "assistant")
    session.add(reply["run"], "direction", "Use minutes")
    branch, text, _ = session.retry_branch(reply["id"])
    engine.run(branch, text, demo=True, document=session.retry_document(reply["id"])["name"])
    corrected = prompt + "\n\nUser correction: Use minutes"
    assert seen == [(prompt, message), (corrected, corrected + message[len(prompt) :])]


def test_chat_followup_preserves_document_context_without_resending_large_prompt(
    sample_report, tmp_path, monkeypatch
):
    from uuid import uuid4

    from reflexio_agent.core import engine
    from reflexio_agent.core.sessions import Session

    monkeypatch.setenv("REFLEXIO_HOME", str(tmp_path))
    session = Session(str(uuid4()))
    contexts = []
    session.set_title("Document")
    monkeypatch.setattr(
        engine.Requests,
        "ask",
        lambda self, messages, purpose, **kwargs: (
            {"reply": contexts.append(messages[1]["content"]) or "OK"}
            if purpose == "chat"
            else {"changes": []}
        ),
    )
    section = "\n\nAttached document: report.pdf\n\n" + documents.extract_text(
        sample_report, ".pdf"
    )
    engine.run(
        session,
        "x" * 60_000 + section,
        demo=True,
        document="report.pdf",
        document_size=len(section),
    )
    engine.run(
        session,
        "Which page has the conclusion?",
        demo=True,
        config=engine.settings({"context_window": 16384}),
    )
    assert "Earlier attached document" in contexts[-1]
    assert "[Page 2]\nBike repairs increased by 20 percent." in contexts[-1]
    assert "x" * 12_001 not in contexts[-1]


@pytest.mark.parametrize("readable_choice", [True, False])
def test_word_text_box_uses_one_readable_branch(readable_choice):
    box = "<w:p><w:r><w:t>Box text</w:t></w:r></w:p>"
    drawing = "<w:drawing/>"
    choices = f"<mc:Choice>{box if readable_choice else drawing}</mc:Choice>"
    if readable_choice:
        choices += f"<mc:Choice>{box}</mc:Choice>"
    docx = word_document(
        "<w:p><w:hyperlink><w:r><w:t>Link text</w:t></w:r></w:hyperlink><w:r><w:drawing>"
        '<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
        + choices
        + f"<mc:Fallback>{box}</mc:Fallback>"
        + "</mc:AlternateContent></w:drawing></w:r></w:p>"
    )
    assert documents.extract_text(docx, ".docx") == "Link text\nBox text"
