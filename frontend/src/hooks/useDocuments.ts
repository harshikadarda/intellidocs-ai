import { useCallback, useEffect, useState } from "react";
import { fetchHealth } from "../services/api";
import {
  deleteDocument,
  getDocumentDetail,
  listDocuments,
  uploadDocument,
} from "../services/documentService";
import type {
  DocumentDetailResponse,
  DocumentItem,
  DocumentUploadResponse,
} from "../types/document";
import { useAuth } from "./useAuth";

export function useDocuments() {
  const { token } = useAuth();
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [uploading, setUploading] = useState<boolean>(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [selectedDoc, setSelectedDoc] = useState<DocumentDetailResponse | null>(
    null
  );
  const [loadingDetail, setLoadingDetail] = useState<boolean>(false);
  const [maxUploadSizeMb, setMaxUploadSizeMb] = useState<number>(20);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const refresh = useCallback(
    async (clearError = true) => {
      if (!token) {
        setDocuments([]);
        setLoading(false);
        return;
      }
      setLoading(true);
      if (clearError) {
        setError(null);
      }
      try {
        const res = await listDocuments(token);
        setDocuments(res.items);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load documents");
      } finally {
        setLoading(false);
      }
    },
    [token]
  );

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    let cancelled = false;
    async function loadLimit() {
      try {
        const health = await fetchHealth();
        if (!cancelled && typeof health.max_upload_size_mb === "number") {
          setMaxUploadSizeMb(health.max_upload_size_mb);
        }
      } catch {
        // Keep 20 MB fallback if health check is temporarily unreachable
      }
    }
    void loadLimit();
    return () => {
      cancelled = true;
    };
  }, []);

  const upload = useCallback(
    async (file: File): Promise<DocumentUploadResponse | null> => {
      if (!token) return null;
      setError(null);
      setNotice(null);
      setUploading(true);
      try {
        const result = await uploadDocument(token, file);
        setNotice(
          result.duplicate
            ? `${result.filename}: ${result.message}`
            : `${result.filename} processed (${result.chunk_count} chunks created).`
        );
        await refresh(false);
        return result;
      } catch (err) {
        setError(err instanceof Error ? err.message : "Document upload failed");
        await refresh(false);
        return null;
      } finally {
        setUploading(false);
      }
    },
    [token, refresh]
  );

  const inspect = useCallback(
    async (documentId: string) => {
      if (!token) return;
      if (selectedDoc?.id === documentId) {
        setSelectedDoc(null);
        return;
      }
      setLoadingDetail(true);
      setError(null);
      try {
        const detail = await getDocumentDetail(token, documentId);
        setSelectedDoc(detail);
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Failed to load document chunks"
        );
      } finally {
        setLoadingDetail(false);
      }
    },
    [token, selectedDoc]
  );

  const remove = useCallback(
    async (documentId: string): Promise<boolean> => {
      if (!token) return false;
      setDeletingId(documentId);
      setError(null);
      setNotice(null);
      try {
        await deleteDocument(token, documentId);
        if (selectedDoc?.id === documentId) {
          setSelectedDoc(null);
        }
        setNotice("Document deleted.");
        await refresh(false);
        return true;
      } catch (err) {
        setError(
          err instanceof Error ? err.message : "Failed to delete document"
        );
        return false;
      } finally {
        setDeletingId(null);
      }
    },
    [token, selectedDoc, refresh]
  );

  return {
    documents,
    loading,
    uploading,
    deletingId,
    selectedDoc,
    loadingDetail,
    maxUploadSizeMb,
    error,
    notice,
    setError,
    setSelectedDoc,
    refresh,
    upload,
    inspect,
    remove,
  };
}
