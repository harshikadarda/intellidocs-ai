"""PDF and TXT text extraction preserving 1-based page numbers."""

from dataclasses import dataclass
import io
from typing import List

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.services.text_cleaner import clean_extracted_text


class DocumentExtractionError(ValueError):
    """Raised when text cannot be safely extracted from an uploaded document."""


@dataclass(frozen=True)
class PageContent:
    """Extracted and cleaned text for a single 1-based document page."""

    page_number: int
    text: str


def _extract_pdf_with_pymupdf(file_bytes: bytes) -> List[PageContent] | None:
    """Try PyMuPDF (fitz); return None if unavailable or blocked by OS policy."""
    try:
        import fitz  # type: ignore
    except (ImportError, OSError):
        return None

    pages: List[PageContent] = []
    try:
        with fitz.open(stream=file_bytes, filetype="pdf") as pdf_doc:
            if pdf_doc.is_encrypted:
                raise DocumentExtractionError(
                    "Encrypted or password-protected PDFs are not supported."
                )
            for idx, page in enumerate(pdf_doc, start=1):
                cleaned = clean_extracted_text(page.get_text("text") or "")
                if cleaned:
                    pages.append(PageContent(page_number=idx, text=cleaned))
    except DocumentExtractionError:
        raise
    except Exception as exc:
        raise DocumentExtractionError(
            "Uploaded PDF file is corrupted or could not be parsed."
        ) from exc

    return pages


def _extract_pdf_with_pypdf(file_bytes: bytes) -> List[PageContent]:
    """Pure-Python PDF text extraction fallback preserving 1-based page numbers."""
    try:
        reader = PdfReader(io.BytesIO(file_bytes), strict=False)
    except (PdfReadError, Exception) as exc:
        raise DocumentExtractionError(
            "Uploaded PDF file is corrupted or could not be parsed."
        ) from exc

    if reader.is_encrypted:
        raise DocumentExtractionError(
            "Encrypted or password-protected PDFs are not supported."
        )

    pages: List[PageContent] = []
    try:
        for idx, page in enumerate(reader.pages, start=1):
            raw_text = page.extract_text() or ""
            cleaned = clean_extracted_text(raw_text)
            if cleaned:
                pages.append(PageContent(page_number=idx, text=cleaned))
    except Exception as exc:
        raise DocumentExtractionError(
            "Failed while reading pages from the PDF file; it may be corrupted."
        ) from exc

    return pages


def extract_pdf_pages(file_bytes: bytes) -> List[PageContent]:
    """Extract non-empty text pages from a PDF with 1-based page numbers."""
    pages = _extract_pdf_with_pymupdf(file_bytes)
    if pages is None:
        pages = _extract_pdf_with_pypdf(file_bytes)

    if not pages:
        raise DocumentExtractionError(
            "No extractable text found in PDF. Empty or scanned image-only PDFs "
            "are not supported because OCR is not enabled."
        )

    return pages


def decode_txt_bytes(file_bytes: bytes) -> str:
    """Decode text file bytes with UTF-8 priority and safe legacy encoding fallbacks."""
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return file_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue

    raise DocumentExtractionError(
        "Unable to decode text file using UTF-8 or standard fallback encodings."
    )


def extract_txt_pages(file_bytes: bytes) -> List[PageContent]:
    """Extract and clean text from a TXT document as page 1."""
    decoded = decode_txt_bytes(file_bytes)
    cleaned = clean_extracted_text(decoded)
    if not cleaned:
        raise DocumentExtractionError(
            "Text file contains no readable content after whitespace cleanup."
        )
    return [PageContent(page_number=1, text=cleaned)]
