"""Extract bounded text from common report formats on the agent host."""

import json
import subprocess
import sys
from io import BytesIO
from threading import BoundedSemaphore
from uuid import uuid4
from zipfile import ZipFile

from reflexio_agent.core.sessions import run_completed

BINARY_DOCUMENT_SUFFIXES = {".pdf", ".docx"}
DOCUMENT_SUFFIXES = BINARY_DOCUMENT_SUFFIXES | {
    ".txt",
    ".md",
    ".markdown",
    ".html",
    ".htm",
    ".csv",
    ".json",
}
MAX_DOCUMENT_BYTES = 10_000_000
MAX_DOCUMENT_TEXT = 32_000
MAX_PDF_PAGES = 120
_extract_slot = BoundedSemaphore(1)


class DocumentError(ValueError):
    """A user-facing extraction failure."""


def document_section(name: str, content: str) -> str:
    """Use the same authored-text boundary as the chat's other file attachments."""
    tag = uuid4().hex[:16]
    safe_name = " ".join(name.split())
    return f"\n\n[Attached file {tag}: {safe_name}]\n{content}\n[End of attached file {tag}]"


def split_document_turn(message: str, metadata: dict) -> tuple[str, str]:
    size = metadata.get("section_size", 0)
    if 0 < size <= len(message):
        return message[:-size], message[-size:][: MAX_DOCUMENT_TEXT + 500]
    return message, ""


def earlier_document(history, recent):
    """Return the prompt and bounded source text for the latest completed report."""
    completed = {row["run"] for row in history if run_completed(row)}
    prompts = {
        row["run"]: row["data"]
        for row in recent
        if row["kind"] == "user" and row["run"] in completed
    }
    for row in reversed(history):
        if row["kind"] != "document_attachment" or row["run"] not in prompts:
            continue
        prompt, excerpt = split_document_turn(prompts[row["run"]], row["data"])
        if excerpt:
            return row["run"], prompt, excerpt
    return None, "", ""


def extract_text(data: bytes, suffix: str) -> str:
    if not 0 < len(data) <= MAX_DOCUMENT_BYTES:
        raise ValueError("Choose a non-empty PDF or Word document up to 10 MB.")
    if suffix not in BINARY_DOCUMENT_SUFFIXES:
        raise ValueError("Choose a PDF or Word (.docx) document.")
    if not _extract_slot.acquire(blocking=False):
        raise ValueError("Another document is being read. Try again in a moment.")
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-B",  # A child interpreter must also leave the signed Mac bundle untouched.
                "-c",
                "from reflexio_agent.core.documents import worker; worker()",
                suffix,
            ],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Reading this document took too long. Try a smaller excerpt.") from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError("Could not read this document.") from exc
    finally:
        _extract_slot.release()
    reply = json.loads(result.stdout)
    if "error" in reply:
        raise ValueError(reply["error"])
    return reply["text"]


def pdf_text(data):
    from pypdf import Configuration, PdfReader, apply_configuration

    with apply_configuration(
        Configuration(
            array_based_stream_maximum_output_length=4_000_000,
            zlib_maximum_output_length=4_000_000,
            brotli_maximum_output_length=4_000_000,
            lzw_maximum_output_length=4_000_000,
            run_length_maximum_output_length=4_000_000,
            page_tree_maximum_page_entries=10_000,
            xform_maximum_invocations_per_extraction=500,
            jbig2dec_binary=None,
        )
    ):
        pdf = PdfReader(BytesIO(data), xref_stream_maximum_entries=100_000)
        if pdf.is_encrypted:
            raise DocumentError("Unlock the PDF before attaching it.")
        remaining = MAX_DOCUMENT_TEXT
        pages = []
        for number, page in enumerate(pdf.pages[:MAX_PDF_PAGES], start=1):
            if text := page.extract_text().strip():
                section = f"[Page {number}]\n{text}"
                pages.append(section[:remaining])
                remaining -= len(section) + 2
                if remaining <= 0:
                    break
        if not pages:
            raise DocumentError("The PDF has no readable text. Attach a searchable copy.")
        return "\n\n".join(pages), remaining <= 0 or len(pdf.pages) > MAX_PDF_PAGES


def paragraph_runs(paragraph, word):
    pending = list(reversed(list(paragraph)))
    while pending:
        node = pending.pop()
        if node.tag == word + "r":
            yield node
        elif node.tag != word + "p":
            pending.extend(reversed(list(node)))


def docx_text(data):
    from defusedxml.ElementTree import fromstring

    with ZipFile(BytesIO(data)) as archive, archive.open("word/document.xml") as stream:
        payload = stream.read(4_000_001)
    if len(payload) > 4_000_000:
        raise DocumentError("The Word document is too complex. Try a smaller excerpt.")
    root = fromstring(payload)
    word = root.tag.split("}", 1)[0] + "}"
    compatibility = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
    for alternative in reversed(list(root.iter(compatibility + "AlternateContent"))):
        # Word can store the same drawing in multiple representations. Keep one
        # readable version, using fallback text if none of the choices has any.
        branches = alternative.findall(compatibility + "Choice") + alternative.findall(
            compatibility + "Fallback"
        )
        chosen = next(
            (
                branch
                for branch in branches
                if any(
                    node.text and node.text.strip()
                    for run in branch.iter(word + "r")
                    for node in run.findall(word + "t")
                )
            ),
            None,
        )
        for branch in branches:
            if branch is not chosen:
                alternative.remove(branch)
    separators = {word + "tab": "\t", word + "br": "\n", word + "cr": "\n"}
    text = "\n".join(
        "".join(
            (node.text or "") if node.tag == word + "t" else separators.get(node.tag, "")
            for run in paragraph_runs(paragraph, word)
            for node in run
        )
        for paragraph in root.iter(word + "p")
    ).strip()
    if not text:
        raise DocumentError("The Word document has no readable text.")
    return text[:MAX_DOCUMENT_TEXT], len(text) > MAX_DOCUMENT_TEXT


def worker():
    try:
        data = sys.stdin.buffer.read(MAX_DOCUMENT_BYTES)
        extract = pdf_text if sys.argv[1] == ".pdf" else docx_text
        text, truncated = extract(data)
        if truncated:
            text += "\n\n[Only an excerpt of the document was extracted.]"
        reply = {"text": text.replace("\x00", "")}
    except DocumentError as exc:
        reply = {"error": str(exc)}
    except Exception:
        reply = {"error": "Could not read this document. Choose a valid PDF or Word file."}
    print(json.dumps(reply))
