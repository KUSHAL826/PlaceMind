"""Document text extraction using PyMuPDF (PDF) and python-docx (DOCX)."""

from __future__ import annotations

import io
from dataclasses import dataclass, field

import docx
import fitz  # PyMuPDF


class ExtractionError(ValueError):
    """Raised when a document is corrupted, encrypted, or unreadable."""


@dataclass
class ExtractedDocument:
    text: str
    page_count: int
    ocr_required: bool
    layout_notes: list[str] = field(default_factory=list)


def extract_resume_text(content: bytes, mime_type: str) -> ExtractedDocument:
    """Extract text from PDF or DOCX and detect scanned PDFs needing OCR."""
    if mime_type == "application/pdf":
        return _extract_pdf(content)
    if (
        mime_type
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ):
        return _extract_docx(content)
    raise ExtractionError(f"Unsupported resume MIME type: {mime_type}")


def _extract_pdf(content: bytes) -> ExtractedDocument:
    try:
        doc = fitz.open(stream=content, filetype="pdf")
    except Exception as exc:
        raise ExtractionError(f"Corrupted or unreadable PDF: {exc}") from exc

    try:
        if doc.is_encrypted:
            raise ExtractionError("Password-protected PDFs are not supported.")
        page_count = len(doc)
        if page_count == 0:
            raise ExtractionError("PDF contains zero pages.")

        pages_text: list[str] = []
        image_count = 0
        multi_block_pages = 0
        for page in doc:
            txt = page.get_text("text") or ""
            pages_text.append(txt.strip())
            image_count += len(page.get_images(full=False))
            blocks = page.get_text("blocks") or []
            # Heuristic: check if horizontal block coordinates suggest multi-column layout
            x_starts = sorted({round(b[0], -1) for b in blocks if len(b) >= 5 and str(b[4]).strip()})
            if len(x_starts) >= 3:
                multi_block_pages += 1

        combined = "\n\n".join(t for t in pages_text if t).strip()
        layout_notes: list[str] = []
        if multi_block_pages > 0:
            layout_notes.append(
                "Multi-column or complex block alignment detected; verify reading order in plain-text parsers."
            )
        if page_count > 2:
            layout_notes.append(
                f"Resume spans {page_count} pages; consider condensing to 1-2 pages for campus placements."
            )

        # Detect scanned PDF (minimal selectable text, typically with embedded page images)
        if len(combined) < 40:
            return ExtractedDocument(
                text="",
                page_count=page_count,
                ocr_required=True,
                layout_notes=layout_notes
                + [
                    "Little or no selectable text found in PDF. Document appears to be scanned/image-based and requires OCR."
                ],
            )

        return ExtractedDocument(
            text=combined,
            page_count=page_count,
            ocr_required=False,
            layout_notes=layout_notes,
        )
    finally:
        doc.close()


def _extract_docx(content: bytes) -> ExtractedDocument:
    try:
        document = docx.Document(io.BytesIO(content))
    except Exception as exc:
        raise ExtractionError(f"Corrupted or unreadable DOCX: {exc}") from exc

    parts: list[str] = []
    for p in document.paragraphs:
        if p.text.strip():
            parts.append(p.text.strip())
    table_count = len(document.tables)
    for tbl in document.tables:
        for row in tbl.rows:
            row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
            if row_text:
                parts.append(row_text)

    combined = "\n".join(parts).strip()
    if not combined:
        raise ExtractionError("DOCX document contains no extractable text.")

    notes: list[str] = []
    if table_count > 0:
        notes.append(
            f"Document uses {table_count} table(s); clean simple tables parse fine in modern ATS, though complex nested tables can reorder cells."
        )
    return ExtractedDocument(
        text=combined,
        page_count=1,
        ocr_required=False,
        layout_notes=notes,
    )
