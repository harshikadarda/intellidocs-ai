"""Persistent file and chunk JSON storage abstraction (Local FS and Supabase Storage)."""

from abc import ABC, abstractmethod
import logging
from pathlib import Path
from typing import Optional
import uuid

import httpx

from app.core.config import ROOT_DIR, Settings
from app.utils.file_validation import resolve_user_storage_path

logger = logging.getLogger(__name__)


class StorageConfigurationError(RuntimeError):
    """Raised when remote storage credentials or configuration are missing."""


class StorageServiceError(RuntimeError):
    """Raised when a file or chunk storage operation fails."""


def _resolve_configured_dir(configured_path: str) -> Path:
    path = Path(configured_path)
    if path.is_absolute():
        return path
    return (ROOT_DIR / path).resolve()


def _resolve_chunk_file_path(
    chunks_base: Path,
    user_id: uuid.UUID,
    document_id: uuid.UUID,
) -> Path:
    resolved_base = chunks_base.resolve()
    target = (resolved_base / str(user_id) / f"{document_id}.json").resolve()
    if not target.is_relative_to(resolved_base):
        raise ValueError("Resolved chunk path escapes configured storage directory.")
    return target


def _safe_unlink(path: Path) -> None:
    try:
        if path.exists() and path.is_file():
            path.unlink()
    except OSError:
        pass


def build_supabase_object_key(
    category: str,
    user_id: uuid.UUID,
    filename: str,
) -> str:
    """Build a traversal-safe Supabase Storage object key scoped strictly to user_id."""
    if category not in {"uploads", "chunks"}:
        raise StorageServiceError(f"Unsupported storage category '{category}'.")
    clean_name = filename.strip().lstrip("/")
    if not clean_name or "/" in clean_name or "\\" in clean_name or ".." in clean_name:
        raise StorageServiceError("Invalid object key filename.")
    return f"{category}/{user_id}/{clean_name}"


class StorageProvider(ABC):
    """Storage interface separating document persistence from local disk."""

    @abstractmethod
    def save_document_file(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        extension: str,
        content: bytes,
    ) -> None:
        """Persist raw uploaded PDF or TXT bytes scoped to user_id."""

    @abstractmethod
    def read_document_file(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        extension: str,
    ) -> Optional[bytes]:
        """Retrieve raw uploaded document bytes if present."""

    @abstractmethod
    def save_document_chunks(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        chunks_json: str,
    ) -> None:
        """Persist extracted JSON chunk summaries scoped to user_id."""

    @abstractmethod
    def load_document_chunks(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> Optional[str]:
        """Load persisted JSON chunk summaries, or None if missing."""

    @abstractmethod
    def delete_document_artifacts(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        extension: str,
    ) -> None:
        """Delete raw file and JSON chunk artifacts for a document."""


class LocalStorageProvider(StorageProvider):
    """Local filesystem storage provider used for development and unit tests."""

    def __init__(self, settings: Settings) -> None:
        self._upload_base = _resolve_configured_dir(settings.upload_directory)
        self._chunks_base = _resolve_configured_dir(settings.chunks_directory)

    def save_document_file(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        extension: str,
        content: bytes,
    ) -> None:
        upload_path = resolve_user_storage_path(
            base_dir=self._upload_base,
            user_id=user_id,
            document_id=document_id,
            extension=extension,
        )
        upload_path.parent.mkdir(parents=True, exist_ok=True)
        upload_path.write_bytes(content)

    def read_document_file(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        extension: str,
    ) -> Optional[bytes]:
        upload_path = resolve_user_storage_path(
            base_dir=self._upload_base,
            user_id=user_id,
            document_id=document_id,
            extension=extension,
        )
        if not upload_path.exists():
            return None
        return upload_path.read_bytes()

    def save_document_chunks(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        chunks_json: str,
    ) -> None:
        chunk_path = _resolve_chunk_file_path(
            chunks_base=self._chunks_base,
            user_id=user_id,
            document_id=document_id,
        )
        chunk_path.parent.mkdir(parents=True, exist_ok=True)
        chunk_path.write_text(chunks_json, encoding="utf-8")

    def load_document_chunks(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> Optional[str]:
        chunk_path = _resolve_chunk_file_path(
            chunks_base=self._chunks_base,
            user_id=user_id,
            document_id=document_id,
        )
        if not chunk_path.exists():
            return None
        return chunk_path.read_text(encoding="utf-8")

    def delete_document_artifacts(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        extension: str,
    ) -> None:
        upload_path = resolve_user_storage_path(
            base_dir=self._upload_base,
            user_id=user_id,
            document_id=document_id,
            extension=extension,
        )
        chunk_path = _resolve_chunk_file_path(
            chunks_base=self._chunks_base,
            user_id=user_id,
            document_id=document_id,
        )
        _safe_unlink(upload_path)
        _safe_unlink(chunk_path)


class SupabaseStorageProvider(StorageProvider):
    """Private Supabase Storage REST provider preserving user-scoped object paths."""

    def __init__(
        self,
        settings: Settings,
        client: httpx.Client | None = None,
    ) -> None:
        base_url = settings.supabase_url.strip().rstrip("/")
        service_key = settings.supabase_service_role_key.strip()
        bucket = settings.supabase_storage_bucket.strip()

        if not base_url or not service_key or not bucket:
            raise StorageConfigurationError(
                "Supabase Storage requires SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, "
                "and SUPABASE_STORAGE_BUCKET to be configured."
            )

        self._base_url = base_url
        self._service_key = service_key
        self._bucket = bucket
        self._timeout = settings.supabase_storage_timeout
        self._injected_client = client

    def _headers(self, content_type: Optional[str] = None, upsert: bool = False) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._service_key}",
            "apikey": self._service_key,
        }
        if content_type:
            headers["Content-Type"] = content_type
        if upsert:
            headers["x-upsert"] = "true"
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str],
        content: Optional[bytes] = None,
        json_body: Optional[dict] = None,
    ) -> httpx.Response:
        url = f"{self._base_url}{path}"
        try:
            if self._injected_client is not None:
                return self._injected_client.request(
                    method,
                    url,
                    headers=headers,
                    content=content,
                    json=json_body,
                    timeout=self._timeout,
                )
            with httpx.Client(timeout=self._timeout) as client:
                return client.request(
                    method,
                    url,
                    headers=headers,
                    content=content,
                    json=json_body,
                )
        except httpx.RequestError as exc:
            logger.error("Supabase Storage network failure on %s: %s", method, type(exc).__name__)
            raise StorageServiceError(
                "Unable to reach persistent document storage service."
            ) from exc

    def _upload_object(self, key: str, data: bytes, content_type: str) -> None:
        resp = self._request(
            "POST",
            f"/storage/v1/object/{self._bucket}/{key}",
            headers=self._headers(content_type=content_type, upsert=True),
            content=data,
        )
        if resp.status_code >= 400:
            logger.error(
                "Supabase Storage upload failed: status=%d key=%s",
                resp.status_code,
                key,
            )
            raise StorageServiceError(
                f"Persistent storage upload failed with HTTP {resp.status_code}."
            )

    def _download_object(self, key: str) -> Optional[bytes]:
        resp = self._request(
            "GET",
            f"/storage/v1/object/{self._bucket}/{key}",
            headers=self._headers(),
        )
        if resp.status_code in {400, 404}:
            return None
        if resp.status_code >= 400:
            logger.error(
                "Supabase Storage download failed: status=%d key=%s",
                resp.status_code,
                key,
            )
            raise StorageServiceError(
                f"Persistent storage retrieval failed with HTTP {resp.status_code}."
            )
        return resp.content

    def save_document_file(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        extension: str,
        content: bytes,
    ) -> None:
        clean_ext = extension.strip().lower().lstrip(".")
        key = build_supabase_object_key("uploads", user_id, f"{document_id}.{clean_ext}")
        mime = "application/pdf" if clean_ext == "pdf" else "text/plain; charset=utf-8"
        self._upload_object(key, content, mime)

    def read_document_file(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        extension: str,
    ) -> Optional[bytes]:
        clean_ext = extension.strip().lower().lstrip(".")
        key = build_supabase_object_key("uploads", user_id, f"{document_id}.{clean_ext}")
        return self._download_object(key)

    def save_document_chunks(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        chunks_json: str,
    ) -> None:
        key = build_supabase_object_key("chunks", user_id, f"{document_id}.json")
        self._upload_object(key, chunks_json.encode("utf-8"), "application/json")

    def load_document_chunks(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> Optional[str]:
        key = build_supabase_object_key("chunks", user_id, f"{document_id}.json")
        raw = self._download_object(key)
        return raw.decode("utf-8") if raw is not None else None

    def delete_document_artifacts(
        self,
        user_id: uuid.UUID,
        document_id: uuid.UUID,
        extension: str,
    ) -> None:
        clean_ext = extension.strip().lower().lstrip(".")
        file_key = build_supabase_object_key("uploads", user_id, f"{document_id}.{clean_ext}")
        chunk_key = build_supabase_object_key("chunks", user_id, f"{document_id}.json")
        resp = self._request(
            "DELETE",
            f"/storage/v1/object/{self._bucket}",
            headers=self._headers(content_type="application/json"),
            json_body={"prefixes": [file_key, chunk_key]},
        )
        if resp.status_code >= 400 and resp.status_code != 404:
            logger.error(
                "Supabase Storage deletion failed: status=%d document_id=%s",
                resp.status_code,
                document_id,
            )
            raise StorageServiceError(
                f"Persistent storage deletion failed with HTTP {resp.status_code}."
            )


def build_storage_provider(settings: Settings) -> StorageProvider:
    """Return configured storage provider (local disk or private Supabase Storage)."""
    if settings.storage_backend == "supabase":
        return SupabaseStorageProvider(settings=settings)
    return LocalStorageProvider(settings=settings)
