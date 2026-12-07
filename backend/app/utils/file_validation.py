"""File validation, SHA-256 hashing, and path-traversal-safe storage helpers."""

from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import uuid

ALLOWED_EXTENSIONS = {"pdf", "txt"}
PDF_MAGIC_HEADER = b"%PDF-"
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._ -]+")


class FileValidationError(ValueError):
    """Raised when an uploaded file fails type, size, or content validation."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ValidatedUpload:
    """Validated upload metadata ready for persistence and extraction."""

    safe_filename: str
    file_type: str
    file_hash: str
    file_size: int
    content: bytes


def sanitize_display_filename(raw_filename: str | None) -> str:
    """Strip directory components and unsafe characters from an uploaded filename."""
    if not raw_filename or "\x00" in raw_filename:
        raise FileValidationError("A valid filename is required.")

    # Handle both Windows and POSIX separators regardless of host OS
    basename = raw_filename.replace("\\", "/").split("/")[-1].strip()
    if not basename or basename in {".", ".."}:
        raise FileValidationError("Invalid filename.")

    cleaned = _SAFE_FILENAME_RE.sub("_", basename).strip(" .")
    if not cleaned:
        raise FileValidationError("Filename contains no valid characters.")

    return cleaned[:255]


def validate_upload_file(
    raw_filename: str | None,
    content: bytes,
    max_upload_size_mb: int,
) -> ValidatedUpload:
    """Validate extension, size, non-emptiness, and actual file content bytes."""
    safe_filename = sanitize_display_filename(raw_filename)

    if "." not in safe_filename:
        raise FileValidationError(
            "Unsupported file type. Only .pdf and .txt files are allowed."
        )

    extension = safe_filename.rsplit(".", 1)[-1].lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise FileValidationError(
            f"Unsupported file type '.{extension}'. Only PDF and TXT files are allowed."
        )

    file_size = len(content)
    if file_size == 0:
        raise FileValidationError("Uploaded file is empty (0 bytes).")

    max_bytes = max_upload_size_mb * 1024 * 1024
    if file_size > max_bytes:
        raise FileValidationError(
            f"File size ({file_size} bytes) exceeds the {max_upload_size_mb} MB limit.",
            status_code=413,
        )

    if extension == "pdf":
        # PDF specification allows minor leading whitespace/bytes before %PDF-
        if PDF_MAGIC_HEADER not in content[:1024]:
            raise FileValidationError(
                "Invalid PDF content: file header does not match a valid PDF document."
            )
    elif extension == "txt":
        if b"\x00" in content:
            raise FileValidationError(
                "Invalid TXT content: binary NUL bytes are not allowed in text files."
            )

    file_hash = hashlib.sha256(content).hexdigest()
    return ValidatedUpload(
        safe_filename=safe_filename,
        file_type=extension,
        file_hash=file_hash,
        file_size=file_size,
        content=content,
    )


def resolve_user_storage_path(
    base_dir: Path,
    user_id: uuid.UUID,
    document_id: uuid.UUID,
    extension: str,
) -> Path:
    """Build a UUID-based storage path and verify it stays strictly within base_dir."""
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported extension '{extension}'")

    resolved_base = base_dir.resolve()
    target_path = (resolved_base / str(user_id) / f"{document_id}.{extension}").resolve()
    if not target_path.is_relative_to(resolved_base):
        raise ValueError("Resolved storage path escapes configured storage directory.")

    return target_path
